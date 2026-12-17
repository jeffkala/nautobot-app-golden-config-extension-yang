"""Canonical YANG paths and their per-protocol forms.

A canonical path uses the RESTCONF (RFC 8040) api-path style without the leading `/data/`:
the first node is module-qualified, and a node is module-qualified again only where its module
changes (for example across an augment). List entries carry keys in brackets:

    srl_nokia-system:system/srl_nokia-ntp:ntp/server[address=192.0.2.1]
    openconfig-system:system/config/login-banner
"""

from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr  # noqa: S406 -- used only to escape output, never to parse

from yang_adapters.types import CanonicalPath


class PathError(ValueError):
    """Raised for a canonical path that cannot be parsed or translated."""


@dataclass(frozen=True)
class Segment:
    """One schema node in a canonical path."""

    module: str
    name: str
    keys: tuple[tuple[str, str], ...] = ()


def _split_nodes(path: str) -> list[str]:
    """Split on `/` outside of key brackets (key values such as prefixes may contain `/`)."""
    nodes, current, depth = [], [], 0
    for char in path:
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth < 0:
                raise PathError(f"Unbalanced `]` in path: {path}")
        if char == "/" and depth == 0:
            nodes.append("".join(current))
            current = []
        else:
            current.append(char)
    if depth:
        raise PathError(f"Unbalanced `[` in path: {path}")
    nodes.append("".join(current))
    return nodes


def _parse_node(node: str) -> tuple[str | None, str, tuple[tuple[str, str], ...]]:
    head, _, rest = node.partition("[")
    keys = []
    if rest:
        for predicate in ("[" + rest).split("]")[:-1]:
            key, sep, value = predicate.lstrip("[").partition("=")
            if not sep or not key:
                raise PathError(f"List key must be `[name=value]`: {node}")
            keys.append((key, value))
    module, sep, name = head.rpartition(":")
    if not name:
        raise PathError(f"Empty node name in: {node}")
    return (module if sep else None), name, tuple(keys)


def parse(path: CanonicalPath | str) -> tuple[Segment, ...]:
    """Parse a canonical path into segments, each with its module resolved."""
    text = path.strip().strip("/")
    if not text:
        raise PathError("Empty path")
    segments, module = [], None
    for node in _split_nodes(text):
        node_module, name, keys = _parse_node(node)
        module = node_module or module
        if module is None:
            raise PathError(f"The first node must be module-qualified (`module:node`): {path}")
        segments.append(Segment(module=module, name=name, keys=keys))
    return tuple(segments)


def keyless(path: CanonicalPath | str) -> str:
    """The schema path of `path`: list keys dropped, modules named only where they change (as `PathInfo.path`)."""
    nodes, module = [], None
    for segment in parse(path):
        nodes.append(segment.name if segment.module == module else f"{segment.module}:{segment.name}")
        module = segment.module
    return "/".join(nodes)


def default_gnmi_origin(path: CanonicalPath | str) -> str | None:
    """Return `openconfig` for OpenConfig paths, `None` (the device's native origin) otherwise."""
    return "openconfig" if parse(path)[0].module.startswith("openconfig-") else None


def to_gnmi(path: CanonicalPath | str, origin: str | None = None) -> str:
    """Return the gNMI path string (`origin:/a/b[k=v]` or `/a/b[k=v]`) for a canonical path.

    `origin` overrides `default_gnmi_origin`; pass an empty string to force no origin.
    """
    elements = "".join(
        f"/{segment.name}" + "".join(f"[{key}={value}]" for key, value in segment.keys) for segment in parse(path)
    )
    resolved = default_gnmi_origin(path) if origin is None else origin
    return f"{resolved}:{elements}" if resolved else elements


def to_netconf_subtree(paths: list[CanonicalPath | str], namespaces: dict[str, str]) -> str:
    """Return one NETCONF subtree filter selecting all `paths` (RFC 6241 section 6).

    `namespaces` maps module names to XML namespaces, as discovered from the device.
    """
    tree: dict = {}
    for path in paths:
        level = tree
        segments = parse(path)
        for index, segment in enumerate(segments):
            if segment.module not in namespaces:
                raise PathError(f"Unknown module `{segment.module}` in path: {path}")
            node = level.setdefault((segment.module, segment.name, segment.keys), {"children": {}, "all": False})
            if index == len(segments) - 1:
                node["all"] = True
                node["children"] = {}
            if node["all"]:
                break
            level = node["children"]
    return "".join(_render(tree, namespaces, parent_module=None))


def _render(level: dict, namespaces: dict[str, str], parent_module: str | None):
    for (module, name, keys), node in level.items():
        xmlns = f" xmlns={quoteattr(namespaces[module])}" if module != parent_module else ""
        inner = "".join(f"<{key}>{escape(value)}</{key}>" for key, value in keys)
        if not node["all"]:
            inner += "".join(_render(node["children"], namespaces, module))
        yield f"<{name}{xmlns}>{inner}</{name}>" if inner else f"<{name}{xmlns}/>"
