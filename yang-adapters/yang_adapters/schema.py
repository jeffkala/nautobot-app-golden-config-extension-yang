"""Compile YANG module sets with libyang, index their schema paths, and validate data against them.

Sources are handed to libyang through its module callback, so a schema compiles from any store (files,
a database) and every import that cannot be resolved is reported by module name.
"""

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field

import libyang

DATA_NODES = (libyang.SNode.CONTAINER, libyang.SNode.LIST, libyang.SNode.LEAF, libyang.SNode.LEAFLIST)
_DEPENDENCY = re.compile(r"(?<![\w.-])(?:import|include)\s+([\w.-]+)\s*[{;]")
# Comments and quoted strings (descriptions) are removed first so their text cannot look like an import.
_NOISE = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:\\.|[^"\\])*"|\'[^\']*\'', re.DOTALL)


_REVISION = re.compile(r"(?<![\w.-])revision\s+\"?(\d{4}-\d{2}-\d{2})\"?\s*[{;]")
_FEATURE = re.compile(r"(?<![\w.-])feature\s+([\w.-]+)\s*[{;]")
_INCLUDE = re.compile(r"(?<![\w.-])include\s+([\w.-]+)\s*[{;]")


def defined_features(name: str, sources: Mapping[str, str]) -> set[str]:
    """Return the features module `name` defines, including in its submodules."""
    text = _NOISE.sub(" ", sources.get(name, ""))
    features = set(_FEATURE.findall(text))
    for submodule in _INCLUDE.findall(text):
        features |= set(_FEATURE.findall(_NOISE.sub(" ", sources.get(submodule, ""))))
    return features


def source_revision(source: str) -> str | None:
    """Return the newest `revision` date in a YANG source, or `None` when it has none."""
    text = re.sub(r"/\*.*?\*/|//[^\n]*", " ", source, flags=re.DOTALL)
    return max(_REVISION.findall(text), default=None)


def dependencies(source: str) -> set[str]:
    """Return the modules and submodules a YANG source imports or includes."""
    return set(_DEPENDENCY.findall(_NOISE.sub(" ", source)))


def closure(roots: Iterable[str], get_source: Callable[[str], str | None]) -> tuple[dict[str, str], set[str]]:
    """Collect sources for `roots` and everything they import or include, transitively.

    Returns the sources found and the names `get_source` could not provide.
    """
    sources: dict[str, str] = {}
    missing: set[str] = set()
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name in sources or name in missing:
            continue
        source = get_source(name)
        if source is None:
            missing.add(name)
            continue
        sources[name] = source
        pending.extend(dependencies(source))
    return sources, missing


@dataclass(frozen=True)
class PathInfo:
    """One schema node: canonical path (no list keys), YANG keyword, config flag, leaf type, defining module and description."""

    path: str
    kind: str
    config: bool
    type: str | None = None
    module: str = ""
    description: str = ""


@dataclass
class CompiledSchema:
    """A libyang context for one module set. Use as a context manager, or call `close()`."""

    context: libyang.Context
    implemented: tuple[str, ...]
    missing: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    _index: dict[str, PathInfo] | None = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        """Whether every module compiled with all imports resolved."""
        return not self.missing and not self.errors

    def __enter__(self):
        """Return the schema."""
        return self

    def __exit__(self, *exc_info):
        """Free the libyang context."""
        self.close()

    def close(self) -> None:
        """Free the libyang context."""
        self.context.destroy()

    def index(self) -> dict[str, PathInfo]:
        """Return every data node of the implemented modules, keyed by canonical path."""
        if self._index is None:
            self._index = {}
            for name in self.implemented:
                module = self.context.get_module(name)
                for top in module.children():
                    for node in top.iter_tree():
                        if node.nodetype() in DATA_NODES:
                            info = _path_info(node)
                            self._index[info.path] = info
        return self._index

    def paths_under(self, prefixes: Iterable[str]) -> dict[str, PathInfo]:
        """Return the indexed nodes at or below any of `prefixes`."""
        prefixes = tuple(prefixes)
        return {
            path: info
            for path, info in self.index().items()
            if any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes)
        }

    def validate(self, data: str | Mapping) -> list[str]:
        """Return the errors from parsing RFC 7951 JSON config `data` against this schema; empty means valid.

        Unknown nodes, state nodes and values that do not match their types are errors. Constraints that need
        the whole configuration (mandatory nodes, `must`, leafrefs) are not checked, because intended data
        usually covers only part of a device's config.
        """
        text = data if isinstance(data, str) else json.dumps(data)
        try:
            node = self.context.parse_data_mem(text, "json", strict=True, no_state=True, parse_only=True)
        except libyang.LibyangError as error:
            return [str(error)]
        if node is not None:
            node.free()
        return []


def _segment(node: libyang.SNode, parent_module: str | None) -> str:
    module = node.module().name()
    return node.name() if module == parent_module else f"{module}:{node.name()}"


def _path_info(node: libyang.SNode) -> PathInfo:
    chain = []
    current = node
    while current is not None:
        if current.nodetype() in DATA_NODES:
            chain.append(current)
        current = current.parent()
    segments, module = [], None
    for item in reversed(chain):
        segments.append(_segment(item, module))
        module = item.module().name()
    leaf_type = None
    if node.nodetype() in (libyang.SNode.LEAF, libyang.SNode.LEAFLIST):
        node_type = node.type()
        typedef = node_type.typedef()
        basename = node_type.basename()
        leaf_type = basename if typedef is None else f"{typedef.name()} ({basename})"
    return PathInfo(
        path="/".join(segments),
        kind=node.keyword(),
        config=not node.config_false(),
        type=leaf_type,
        module=node.module().name(),
        # Descriptions are wrapped and indented in the source; one line reads and searches better.
        description=" ".join((node.description() or "").split()),
    )


_SUBMODULE = re.compile(r"^\s*submodule\s", re.MULTILINE)
# libyang names the offending module in `from module "x"` when it can, else in the schema path.
_CULPRITS = (re.compile(r'from module "([\w.-]+)"'), re.compile(r"Schema path: /([\w.-]+):"))
# YANG 1.1 (RFC 7950 section 6.1.3) made an unknown escape such as `\u` in a double-quoted string an error; YANG 1.0
# did not, and tools read it as a literal backslash. libyang rejects one on a continuation line of a multi-line string,
# as in Arista EOS's `openconfig-bgp-neighbor`.
_UNKNOWN_ESCAPE = re.compile(
    r"Double-quoted string unknown special character .*?\(line (\d+)\): Parsing (?:sub)?module \"([\w.-]+)\" failed"
)
_ESCAPE = re.compile(r"\\(.)")
# libyang compares a deviation's deleted default literally, so `"pfx:IDENTITY"` does not match the target's
# equivalent `"IDENTITY"`. SR Linux's openconfig-srl-deviations has this; the rewrite keeps the meaning.
_DEFAULT_MISMATCH = re.compile(
    r'Invalid deviation deleting "default" property "([\w.-]+):([\w.-]+)" which does not match '
    r'the target\'s property value "\2"'
)


def is_submodule(source: str) -> bool:
    """Whether a YANG source is a submodule (compiled only through the module that includes it)."""
    return bool(_SUBMODULE.search(_NOISE.sub(" ", source)))


def compile_modules(
    sources: Mapping[str, str],
    implement: Mapping[str, Iterable[str]],
    max_skipped: int = 10,
) -> CompiledSchema:
    """Compile `implement` (module name -> enabled features) using `sources` (name -> YANG text).

    Pass every module the device implements: deviation modules apply their deviations when implemented, and
    modules whose identities or features are referenced must be implemented too. A module's features are
    limited to those it defines, because servers such as SR Linux report features under modules that only
    use them. Submodules are compiled through their modules. Imports and includes resolve from `sources`
    only; unresolved names are returned in `missing`.

    All modules are implemented first and compiled once, so load order does not matter. If libyang rejects
    a module (for example a vendor deviation that does not match its target), that module is left out, the
    rest is compiled again, and the module and reason are returned in `errors`. Two vendor defects are rewritten
    instead, and reported in `warnings`: a deviation that deletes a prefixed default equal to the target's unprefixed
    one, and an unknown escape in a double-quoted string, which keeps its backslash as YANG 1.0 tools read it.
    """
    sources = dict(sources)
    names = [name for name in implement if name in sources and not is_submodule(sources[name])]
    skipped: dict[str, str] = {}
    warnings: list[str] = []
    while True:
        context, missing = _new_context(sources)
        loaded = [name for name in names if name not in skipped]
        try:
            for name in loaded:
                enabled = tuple(sorted(set(implement[name]) & defined_features(name, sources)))
                context.load_module(name, enabled_features=enabled)
            context.compile_schema()
        except libyang.LibyangError as error:
            context.destroy()
            escaped = _rewrite_escapes(sources, str(error))
            if escaped:
                warnings.append(f"{escaped}: kept the backslash of an unknown escape in a double-quoted string")
                continue
            culprit = next((m for p in _CULPRITS for m in p.findall(str(error)) if m in loaded), None)
            if culprit and _rewrite_default(sources, culprit, str(error)):
                warnings.append(f"{culprit}: rewrote a prefixed default in a `deviate delete` ({error})")
                continue
            if culprit is None or len(skipped) >= max_skipped:
                errors = [*(f"{name}: {reason}" for name, reason in skipped.items()), str(error)]
                return CompiledSchema(_new_context({})[0], (), tuple(sorted(missing)), tuple(errors), tuple(warnings))
            skipped[culprit] = str(error)
            continue
        errors = tuple(f"{name}: {reason}" for name, reason in skipped.items())
        return CompiledSchema(context, tuple(loaded), tuple(sorted(missing)), errors, tuple(warnings))


def _rewrite_escapes(sources: dict[str, str], message: str) -> str | None:
    """Double the backslash of each unknown escape on the line libyang names; return where, or `None`."""
    match = _UNKNOWN_ESCAPE.search(message)
    if match is None or match.group(2) not in sources:
        return None
    line_number, name = int(match.group(1)), match.group(2)
    lines = sources[name].splitlines(keepends=True)
    if not 0 < line_number <= len(lines):
        return None
    line = lines[line_number - 1]
    fixed = _ESCAPE.sub(lambda m: m.group(0) if m.group(1) in 'nt"\\' else "\\\\" + m.group(1), line)
    if fixed == line:
        return None
    lines[line_number - 1] = fixed
    sources[name] = "".join(lines)
    return f"{name} line {line_number}"


def _rewrite_default(sources: dict[str, str], module: str, message: str) -> bool:
    match = _DEFAULT_MISMATCH.search(message)
    if match is None:
        return False
    prefixed, plain = f"{match.group(1)}:{match.group(2)}", match.group(2)
    pattern = re.compile(rf'(default\s+)"?{re.escape(prefixed)}"?(\s*;)')
    rewritten, count = pattern.subn(rf'\1"{plain}"\2', sources[module])
    if not count:
        return False
    sources[module] = rewritten
    return True


def _new_context(sources: Mapping[str, str]) -> tuple[libyang.Context, set[str]]:
    context = libyang.Context(disable_searchdirs=True, explicit_compile=True)
    missing: set[str] = set()

    def _load(mod_name, mod_rev, submod_name, submod_rev):  # pylint: disable=unused-argument
        name = submod_name or mod_name
        if name in sources:
            return "yang", sources[name]
        missing.add(name)
        return None

    context.external_module_loader.set_module_data_clb(_load)
    return context, missing


@dataclass(frozen=True)
class SchemaChange:
    """A path that differs between two indexed schemas."""

    path: str
    change: str  # "added" | "removed" | "type-changed" | "kind-changed" | "config-changed"
    before: str | None = None
    after: str | None = None


def compare(old: Mapping[str, PathInfo], new: Mapping[str, PathInfo]) -> list[SchemaChange]:
    """Return the paths added, removed, or changed in kind, config flag or leaf type, ordered by path."""
    changes = []
    for path in sorted(old.keys() | new.keys()):
        before, after = old.get(path), new.get(path)
        if before is None:
            changes.append(SchemaChange(path, "added", after=after.kind))
        elif after is None:
            changes.append(SchemaChange(path, "removed", before=before.kind))
        elif before.kind != after.kind:
            changes.append(SchemaChange(path, "kind-changed", before.kind, after.kind))
        elif before.config != after.config:
            changes.append(SchemaChange(path, "config-changed", str(before.config), str(after.config)))
        elif before.type != after.type:
            changes.append(SchemaChange(path, "type-changed", before.type, after.type))
    return changes
