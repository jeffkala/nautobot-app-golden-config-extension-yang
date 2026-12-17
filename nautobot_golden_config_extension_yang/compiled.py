"""A process-wide cache of compiled SchemaSets for backups and compliance.

Compiling the SR Linux catalog scope takes about a second, and Golden Config computes compliance once per rule
per device, so each SchemaSet is compiled once per process. A libyang context is not safe for concurrent use,
and Nornir runs devices in threads, so each cached schema is used by one thread at a time.
"""

import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager

from yang_adapters.schema import CompiledSchema

from nautobot_golden_config_extension_yang.discovery import compile_schema_set
from nautobot_golden_config_extension_yang.models import SchemaSet

MAX_CACHED = 4


class _Entry:  # pylint: disable=too-few-public-methods
    def __init__(self):
        self.lock = threading.Lock()
        self.compiled: CompiledSchema | None = None
        self.closed = False


_entries: OrderedDict[tuple, _Entry] = OrderedDict()
_registry = threading.Lock()


@contextmanager
def using_schema(schema_set: SchemaSet) -> Iterator[CompiledSchema]:
    """Yield the compiled schema of `schema_set`, compiling it on first use; other threads wait meanwhile."""
    # The fingerprint changes with any module or source change, so an entry never goes stale.
    key = (schema_set.pk, schema_set.fingerprint)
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
                entry.compiled = compile_schema_set(schema_set)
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
