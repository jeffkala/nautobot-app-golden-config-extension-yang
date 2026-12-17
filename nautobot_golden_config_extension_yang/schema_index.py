"""Path indexes of compiled YANG schemas, generated on demand and cached (SPEC 5: not stored in the database)."""

from django.core.cache import cache
from yang_adapters.schema import PathInfo

from nautobot_golden_config_extension_yang.compiled import compile_schema
from nautobot_golden_config_extension_yang.models import YangSchema

# The fingerprint changes whenever the modules or their sources do, so a cached index never goes stale.
CACHE_KEY = "nautobot_golden_config_extension_yang:index:{fingerprint}"
CACHE_SECONDS = 24 * 60 * 60


def schema_index(yang_schema: YangSchema) -> dict[str, PathInfo]:
    """Return every data node of the schema's in-scope modules, keyed by canonical path without list keys."""
    key = CACHE_KEY.format(fingerprint=yang_schema.fingerprint)
    rows = cache.get(key)
    if rows is None:
        with compile_schema(yang_schema) as compiled:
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
