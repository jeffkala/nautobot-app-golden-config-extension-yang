"""Turn libyang data errors into messages a network engineer can act on (SPEC section 6.6).

`leaf address under /system/ntp/server[address=10.0.0.999]: expected ip-address, got "10.0.0.999"` instead of
libyang's union, pattern and data path detail.
"""

import re

import libyang

from yang_adapters.schema import CompiledSchema

_DATA_PATH = re.compile(r":?\s*Data path: (?P<path>\S+)(?: \(line \d+\))?\s*$", re.S)
_PREFIX = "failed to parse data tree: "
_PREDICATE = re.compile(r"\[(?P<key>[^=\]]+)='(?P<value>[^']*)'\]")


def _readable(path: str) -> str:
    """`/lab-sys:system/ntp/server[address='a']` becomes `/system/ntp/server[address=a]`."""
    return re.sub(r"/[\w.-]+:", "/", _PREDICATE.sub(r"[\g<key>=\g<value>]", path))


def _split(path: str) -> tuple[str, str]:
    parent, _, name = path.rpartition("/")
    return (parent or "/"), _PREDICATE.sub("", name).rpartition(":")[2]


def _schema_node(compiled: CompiledSchema | None, path: str):
    if compiled is None:
        return None
    schema_path = re.sub(r"\[[^\]]*\]", "", path)
    try:
        return next(iter(compiled.context.find_path(schema_path)), None)
    except libyang.LibyangError:
        return None


def _expected(node) -> str | None:
    """A short description of the values a leaf accepts, from its schema type."""
    if not isinstance(node, (libyang.SLeaf, libyang.SLeafList)):
        return None
    leaf_type = node.type()
    enums = [enum.name() for enum in leaf_type.all_enums()] if leaf_type.base() == libyang.Type.ENUM else []
    if enums:
        return "one of " + ", ".join(enums)
    return leaf_type.name().rpartition(":")[2]


def describe(error: str, compiled: CompiledSchema | None = None) -> str:
    """Return a readable message for a libyang data parse or validation error."""
    text = error.removeprefix(_PREFIX).strip()
    match = _DATA_PATH.search(text)
    if not match:
        module = re.search(r'No module named "([^"]+)"', text)
        if module:
            return f"`{module.group(1)}` is not a module of this YANG schema."
        return text
    body, path = text[: match.start()].strip().rstrip("."), match.group("path")
    parent, name = _split(path)
    node = _schema_node(compiled, path)
    kind = node.keyword() if node is not None else "node"
    where = f"{kind} `{name}` under `{_readable(parent)}`"
    return (
        _value_message(body, where, node) or _structure_message(body, where, path, parent, name) or f"{where}: {body}."
    )


def _value_message(body: str, where: str, node) -> str | None:  # pylint: disable=too-many-return-statements
    """A message for a leaf value the type rejects, or `None` for other errors."""
    value = re.search(r'value "([^"]*)"', body) or re.search(r'"([^"]*)"', body)
    if body.startswith(("Invalid union value", "Invalid non-", "Invalid type", "Invalid enumeration", "Invalid value")):
        expected = _expected(node) or re.sub(r"^Invalid (non-[\w-]+ )?(\S+).*$", r"\2", body)
        got = f', got "{value.group(1)}"' if value else ""
        return f"{where}: expected {expected}{got}."
    if body.startswith("Unsatisfied range"):
        return f"{where}: {value.group(1) if value else 'the value'} is out of range{_range(node)}."
    if body.startswith("Unsatisfied pattern"):
        pattern = re.search(r'does not conform to "(.*)"', body)
        return f"{where}: \"{value.group(1) if value else ''}\" does not match the pattern `{pattern.group(1) if pattern else ''}`."
    if body.startswith("Unsatisfied length"):
        return f"{where}: the length of \"{value.group(1) if value else ''}\" is not allowed{_length(node)}."
    return None


def _structure_message(body: str, where: str, path: str, parent: str, name: str) -> str | None:
    """A message for a node in the wrong place or shape, or `None` for other errors."""
    unknown = re.match(r'Node "([^"]+)" not found as a child of "([^"]+)" node', body)
    if unknown:
        return f"`{unknown.group(1)}` is not part of `{_readable(path)}` in this YANG schema; check the spelling, or whether this software version supports it."
    state = re.match(r'Unexpected data state node "([^"]+)"', body)
    if state:
        return f"{where}: it is read-only state data and cannot be configured."
    missing = re.match(r'List instance is missing its key "([^"]+)"', body)
    if missing:
        return f"list `{name}` under `{_readable(parent)}`: an entry is missing its key `{missing.group(1)}`."
    as_object = re.search(r'list "([^"]+)" is represented in input data as name/object', body)
    if as_object:
        return f"list `{as_object.group(1)}` under `{_readable(path)}`: give a list of entries, not a single object."
    return None


# libyang-python reports restrictions written on the leaf's type statement; one inherited unchanged from a
# typedef is not exposed, and the message then leaves the bound out.
def _range(node) -> str:
    ranges = list(node.type().all_ranges()) if isinstance(node, (libyang.SLeaf, libyang.SLeafList)) else []
    return f" {' and '.join(ranges)}" if ranges else ""


def _length(node) -> str:
    lengths = list(node.type().all_lengths()) if isinstance(node, (libyang.SLeaf, libyang.SLeafList)) else []
    return f" (allowed {' and '.join(lengths)})" if lengths else ""
