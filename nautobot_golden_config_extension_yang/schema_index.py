"""Path indexes of compiled SchemaSets, generated on demand and cached (SPEC 5: not stored in the database)."""

from django.core.cache import cache
from yang_adapters.schema import PathInfo

from nautobot_golden_config_extension_yang.discovery import compile_schema_set
from nautobot_golden_config_extension_yang.models import SchemaSet

# The fingerprint changes whenever the modules or their sources do, so a cached index never goes stale.
CACHE_KEY = "nautobot_golden_config_extension_yang:index:{fingerprint}"
CACHE_SECONDS = 24 * 60 * 60


def schema_index(schema_set: SchemaSet) -> dict[str, PathInfo]:
    """Return every data node of the SchemaSet's in-scope modules, keyed by canonical path."""
    key = CACHE_KEY.format(fingerprint=schema_set.fingerprint)
    rows = cache.get(key)
    if rows is None:
        with compile_schema_set(schema_set) as compiled:
            rows = [(info.path, info.kind, info.config, info.type) for info in compiled.index().values()]
        cache.set(key, rows, CACHE_SECONDS)
    return {path: PathInfo(path, kind, config, type_) for path, kind, config, type_ in rows}


def path_tree(paths: dict[str, PathInfo]) -> list[dict]:
    """Nest canonical paths into a tree of `{"name", "info", "children"}` nodes, sorted by name."""
    root: dict = {}
    for path in sorted(paths):
        node = root
        for segment in path.split("/"):
            node = node.setdefault(segment, {})
        node[None] = paths[path]

    def build(level: dict) -> list[dict]:
        return [
            {"name": name, "info": children.get(None), "children": build(children)}
            for name, children in sorted((name, children) for name, children in level.items() if name is not None)
        ]

    return build(root)
