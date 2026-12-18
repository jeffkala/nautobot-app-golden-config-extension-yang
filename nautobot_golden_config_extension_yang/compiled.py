"""Compile YANG schemas, with a process-wide cache for backups, compliance and remediation.

Compiling a whole SR Linux release takes about a second and a half, and Golden Config computes compliance once
per rule per device, so each schema is compiled once per process. A libyang context is not safe for concurrent use,
and Nornir runs devices in threads, so each cached schema is used by one thread at a time.

Nautobot's caching guidance asks for Django's cache instead of in-process caches. A libyang context is a C object
that cannot be stored there, so this cache is the documented exception (ADR-0048): entries are keyed by the schema's
primary key and fingerprint, which changes with any module or source, so they cannot go stale.
"""

import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager

from yang_adapters import schema
from yang_adapters.schema import CompiledSchema

from nautobot_golden_config_extension_yang.models import YangSchema

MAX_CACHED = 4


def compile_schema(yang_schema: YangSchema) -> CompiledSchema:
    """Compile every stored source of a schema with the features the device reported."""
    sources = {module.name: module.source for module in yang_schema.source_modules()}
    return schema.compile_modules(sources, dict.fromkeys(sources, yang_schema.features))


class _Entry:  # pylint: disable=too-few-public-methods
    def __init__(self):
        self.lock = threading.Lock()
        self.compiled: CompiledSchema | None = None
        self.closed = False


_entries: OrderedDict[tuple, _Entry] = OrderedDict()
_registry = threading.Lock()


@contextmanager
def using_schema(yang_schema: YangSchema) -> Iterator[CompiledSchema]:
    """Yield `yang_schema` compiled, compiling it on first use; other threads wait meanwhile."""
    # The fingerprint changes with any module or source change, so an entry never goes stale.
    key = (yang_schema.pk, yang_schema.fingerprint)
    while True:
        evicted = []
        with _registry:
            entry = _entries.get(key)
            if entry is None:
                entry = _entries[key] = _Entry()
                while len(_entries) > MAX_CACHED:
                    evicted.append(_entries.popitem(last=False)[1])
            _entries.move_to_end(key)
        for old in evicted:
            _close(old)
        with entry.lock:
            # Another thread evicted this entry before the lock was free; look it up again.
            if entry.closed:
                continue
            if entry.compiled is None:
                entry.compiled = compile_schema(yang_schema)
            yield entry.compiled
            return


def _close(entry: _Entry) -> None:
    with entry.lock:
        entry.closed = True
        if entry.compiled is not None:
            entry.compiled.close()
            entry.compiled = None


def clear() -> None:
    """Close and forget every cached schema."""
    with _registry:
        entries = list(_entries.values())
        _entries.clear()
    for entry in entries:
        _close(entry)
