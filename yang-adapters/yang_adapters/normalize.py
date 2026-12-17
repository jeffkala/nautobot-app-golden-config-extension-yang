"""Normalize device replies and intended documents to RFC 7951 JSON with libyang (SPEC section 8).

Every document goes through the same steps, so backup and intended data compare only on content:

- parse against the compiled schema; nodes of modules the schema does not hold are dropped,
- drop state (`config false`) nodes,
- sort `ordered-by system` lists by key and leaf-lists by value (libyang does this while parsing);
  `ordered-by user` lists keep their order,
- leave out leaves set to their schema default, unless `strip_defaults` is off.

Documents for one path are RESTCONF-shaped (RFC 8040): `{"<module>:<target node>": value}`.
"""

import json
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import quote, unquote

import libyang
from lxml import etree

from yang_adapters import messages, paths, xmlsafe
from yang_adapters.schema import CompiledSchema
from yang_adapters.types import CanonicalPath, RawResponse


class NormalizeError(ValueError):
    """Raised when data cannot be parsed against the schema."""


def _member(segment: paths.Segment, parent_module: str | None) -> str:
    """RFC 7951 member name: module-qualified at the top and wherever the module changes."""
    return segment.name if segment.module == parent_module else f"{segment.module}:{segment.name}"


def _matches(entry: Any, keys: tuple[tuple[str, str], ...]) -> bool:
    return isinstance(entry, dict) and all(str(entry.get(key)) == value for key, value in keys)


def top_level_key(path: CanonicalPath | str) -> str:
    """The member name a RESTCONF server returns for `path`: its target node, module-qualified."""
    target = paths.parse(path)[-1]
    return f"{target.module}:{target.name}"


def extract(tree: Mapping, path: CanonicalPath | str) -> dict:
    """Return the RESTCONF-shaped document for `path` from a full RFC 7951 tree; `{}` when nothing is there.

    A path ending in a list without keys returns every entry; with keys, the one matching entry.

    Raises:
        paths.PathError: When a list before the target node has no keys, so the path names no single node.
    """
    segments = paths.parse(path)
    current: Any = tree
    module = None
    for index, segment in enumerate(segments):
        last = index == len(segments) - 1
        current = current.get(_member(segment, module)) if isinstance(current, dict) else None
        module = segment.module
        if current is None:
            return {}
        if isinstance(current, list) and segment.keys:
            entries = [entry for entry in current if _matches(entry, segment.keys)]
            if not entries:
                return {}
            current = entries if last else entries[0]
        elif isinstance(current, list) and not last:
            raise paths.PathError(f"List `{segment.name}` needs keys to select an entry: {path}")
    return {top_level_key(path): current}


def embed(document: Mapping, path: CanonicalPath | str) -> dict:
    """Place a RESTCONF-shaped document for `path` back into a full RFC 7951 tree (the inverse of `extract`)."""
    if not document:
        return {}
    segments = paths.parse(path)
    value = document[top_level_key(path)]
    for index in range(len(segments) - 1, -1, -1):
        segment = segments[index]
        parent_module = segments[index - 1].module if index else None
        if segment.keys and index < len(segments) - 1:
            value = [{**dict(segment.keys), **value}]
        value = {_member(segment, parent_module): value}
    return value


def _gnmi_documents(reply: Mapping, requested: Iterable[CanonicalPath | str]) -> list[dict]:
    """Turn each gNMI GetResponse update (`path`, `val`) into an RFC 7951 tree rooted at the top of the schema.

    Servers may leave the first element unqualified. Its module comes from the requested path with the same
    first node and gNMI origin (`origin` on the notification, set by `GnmiAdapter`), so `openconfig-system:system`
    and a native `system` requested together stay apart.
    """
    modules = {}
    for path in requested:
        first = paths.parse(path)[0]
        modules.setdefault((paths.default_gnmi_origin(path) or "", first.name), first.module)
    documents = []
    for notification in reply.get("notification") or []:
        origin = notification.get("origin") or ""
        for update in notification.get("update") or []:
            text = update["path"].strip("/")
            first = text.split("/", 1)[0].split("[", 1)[0]
            if ":" not in first and (origin, first) in modules:
                text = f"{modules[origin, first]}:{text}"
            segments = paths.parse(text)
            value = update.get("val")
            if segments[-1].keys and isinstance(value, dict):
                value = [{**dict(segments[-1].keys), **value}]
            documents.append(embed({top_level_key(text): value}, text))
    return documents


def xml_documents(xml: bytes | str) -> list[str]:
    """The children of each NETCONF `<data>` reply, serialized as sibling elements, one string per reply.

    `xml` is one `<data>` element, or several inside any wrapper element (`NetconfAdapter` sends one request
    per path).
    """
    root = xmlsafe.fromstring(xml)
    replies = [root] if etree.QName(root).localname == "data" else list(root)
    return [
        text for reply in replies if (text := "".join(etree.tostring(child, encoding="unicode") for child in reply))
    ]


def _drop_state(trees: list) -> list:
    """Remove state (`config false`) nodes; return the top-level trees that are configuration.

    State subtrees below the top are unlinked and freed. Top-level state trees are only unlinked: the caller
    frees every top-level tree once.
    """
    for node in [
        node
        for tree in trees
        for node in tree.iter_tree()
        if node.parent() is not None and node.schema().config_false() and not node.parent().schema().config_false()
    ]:
        node.unlink()
        node.free(with_siblings=False)
    kept = []
    for tree in trees:
        if tree.schema().config_false():
            tree.unlink()
        else:
            kept.append(tree)
    return kept


def _parsed(compiled: CompiledSchema, data: str, fmt: str):
    try:
        return compiled.context.parse_data_mem(data, fmt, parse_only=True, json_string_datatypes=fmt == "json")
    except libyang.LibyangError as error:
        raise NormalizeError(str(error)) from error


def _merged(compiled: CompiledSchema, documents: list[str], fmt: str):
    """Parse each document and merge them into one data tree; libyang merges list entries by key."""
    top = None
    for data in documents:
        tree = _parsed(compiled, data, fmt)
        if tree is None:
            continue
        if top is None:
            top = tree
            continue
        try:
            # `destruct` hands the source's nodes to `top`, so the source is never freed separately.
            top.merge(tree, with_siblings=True, destruct=True)
        except libyang.LibyangError as error:
            top.free()
            raise NormalizeError(str(error)) from error
    return top


def _normalized(compiled: CompiledSchema, data: str | list[str], fmt: str, strip_defaults: bool) -> dict:
    """Parse `data` (one document, or several to merge) against the schema, drop state, and print RFC 7951 JSON."""
    top = _merged(compiled, [data] if isinstance(data, str) else data, fmt)
    if top is None:
        return {}
    try:
        trees = list(top.siblings())
        kept = _drop_state(trees)
        if not kept:
            return {}
        text = kept[0].print_mem("json", with_siblings=True, pretty=False, trim_default_values=strip_defaults)
        return json.loads(text) if text else {}
    finally:
        for tree in trees:
            tree.free(with_siblings=False)


def normalize_tree(compiled: CompiledSchema, tree: Mapping, *, strip_defaults: bool = True) -> dict:
    """Normalize a full RFC 7951 tree."""
    return _normalized(compiled, json.dumps(tree), "json", strip_defaults) if tree else {}


def normalize_document(
    compiled: CompiledSchema, document: Mapping, path: CanonicalPath | str, *, strip_defaults: bool = True
) -> dict:
    """Normalize a RESTCONF-shaped document for `path`, such as an intended snippet or a stored backup."""
    return extract(normalize_tree(compiled, embed(document, path), strip_defaults=strip_defaults), path)


def validate_document(compiled: CompiledSchema, document: Mapping, path: CanonicalPath | str) -> list[str]:
    """Return readable errors for a RESTCONF-shaped configuration document for `path`; empty means valid.

    Unlike normalization, unknown nodes (a misspelled leaf in a template) and state nodes are errors.
    """
    if not document:
        return []
    return [messages.describe(error, compiled) for error in compiled.validate(embed(document, path))]


def require_in_schema(compiled: CompiledSchema, path: CanonicalPath | str) -> None:
    """Check that the compiled schema has the node `path` names.

    Parsing drops data of modules the schema does not have, so without this a path outside the schema would
    read as empty instead of failing.

    Raises:
        paths.PathError: When the schema has no such node.
    """
    if paths.keyless(path) not in compiled.index():
        raise paths.PathError(
            f"`{paths.keyless(path)}` is not in the schema set. If its module is advertised, run Discover YANG "
            "Schemas again: rule paths bring their modules into scope."
        )


def response_tree(compiled: CompiledSchema, response: RawResponse, requested: Iterable[CanonicalPath | str]) -> dict:
    """Turn a `get_config` reply (NETCONF XML, gNMI JSON_IETF or a RESTCONF tree) into one RFC 7951 tree, without state, defaults kept.

    Defaults are stripped per rule later, by `normalize_document`.
    """
    # Replies to different paths are parsed separately and merged by libyang, which merges list entries by key.
    if response.encoding == "xml":
        documents = xml_documents(response.data)
        return _normalized(compiled, documents, "xml", strip_defaults=False) if documents else {}
    if response.encoding == "json":
        # A list of RFC 7951 trees, one per path (RESTCONF), or one tree.
        trees = json.loads(response.data)
    else:
        trees = _gnmi_documents(json.loads(response.data), requested)
    documents = [json.dumps(tree) for tree in (trees if isinstance(trees, list) else [trees]) if tree]
    return _normalized(compiled, documents, "json", strip_defaults=False) if documents else {}


# Leaf names treated as secrets by default: devices return them hashed or not at all, so only whether they are
# set is compared (SPEC section 8).
DEFAULT_SECRET_LEAVES = frozenset(
    {
        "admin-password",
        "auth-password",
        "community",
        "key-value",
        "password",
        "password-hashed",
        "private-key",
        "secret",
        "secret-key",
    }
)
MASKED_VALUE = "<masked>"


def _bare(member: str) -> str:
    return member.rpartition(":")[2]


def mask_secrets(document: Any, names: Iterable[str] = DEFAULT_SECRET_LEAVES) -> Any:
    """Replace the value of every leaf named in `names` (module prefix ignored) with `MASKED_VALUE`.

    Works on normalized documents, so the placeholder never has to satisfy the leaf's type.
    """
    names = frozenset(names)
    if isinstance(document, dict):
        return {
            key: MASKED_VALUE
            if _bare(key) in names and not isinstance(value, (dict, list))
            else mask_secrets(value, names)
            for key, value in document.items()
        }
    if isinstance(document, list):
        return [mask_secrets(item, names) for item in document]
    return document


def drop_paths(document: Mapping, relative_paths: Iterable[str]) -> dict:
    """Remove nodes from a RESTCONF-shaped document; paths are relative to its top-level node.

    `server/iburst` removes `iburst` from every `server` entry. Module prefixes and list keys in the paths are
    ignored, so a path applies to every entry of a list.
    """

    def remove(node: Any, names: list[str]) -> Any:
        if isinstance(node, list):
            return [remove(item, names) for item in node]
        if not isinstance(node, dict) or not names:
            return node
        head, rest = names[0], names[1:]
        result = {}
        for key, value in node.items():
            if _bare(key) != head:
                result[key] = value
            elif rest:
                result[key] = remove(value, rest)
        return result

    result = dict(document)
    for relative in relative_paths:
        names = [_bare(part.split("[", 1)[0]) for part in relative.strip("/").split("/") if part]
        if names:
            result = {key: remove(value, names) for key, value in result.items()}
    return result


def canonical_to_restconf(path: CanonicalPath | str, root: str = "/restconf/data") -> str:
    """Return the RESTCONF path for a canonical path: `mod:a/list[k=v]` becomes `<root>/mod:a/list=v`."""
    segments, module = [], None
    for segment in paths.parse(path):
        node = _member(segment, module)
        module = segment.module
        if segment.keys:
            node += "=" + ",".join(quote(value, safe="") for _, value in segment.keys)
        segments.append(node)
    return f"{root.rstrip('/')}/" + "/".join(segments)


def restconf_to_canonical(compiled: CompiledSchema, path: str) -> str:
    """Translate a RESTCONF path (`/restconf/data/mod:a/list=k1,k2`) to a canonical path.

    Segments before the first module-qualified one are the server's root. Key names come from the schema.

    Raises:
        paths.PathError: When there is no module-qualified segment, or a keyed node is not a list in the schema
            or not in it at all.
    """
    segments = path.strip("/").split("/")
    start = next((i for i, seg in enumerate(segments) if ":" in seg.split("=", 1)[0]), None)
    if start is None:
        raise paths.PathError(f"No `module:node` segment in RESTCONF path: {path}")
    canonical, schema_path = [], []
    for segment in segments[start:]:
        node, sep, values = segment.partition("=")
        module, _, name = node.rpartition(":")
        schema_path.append(f"{module}:{name}" if module else name)
        if not sep:
            canonical.append(node)
            continue
        keys = list_keys(compiled, "/" + "/".join(schema_path), path)
        key_values = [unquote(value) for value in values.split(",")]
        if len(keys) != len(key_values):
            raise paths.PathError(f"`{node}` has keys {keys}, got {len(key_values)} value(s): {path}")
        canonical.append(node + "".join(f"[{key}={value}]" for key, value in zip(keys, key_values)))
    return "/".join(canonical)


def list_keys(compiled: CompiledSchema, schema_path: str, path: str) -> list[str]:
    """The key names of the list at `schema_path`; `path` is the RESTCONF path, for the error message."""
    try:
        found = list(compiled.context.find_path(schema_path))
    except libyang.LibyangError as error:
        raise paths.PathError(f"`{schema_path}` is not in the schema: {path}") from error
    if not found or not isinstance(found[0], libyang.SList):
        raise paths.PathError(f"`{schema_path}` is not a list in the schema: {path}")
    return [key.name() for key in found[0].keys()]
