"""Test the process-wide cache of compiled SchemaSets."""

import threading
import time
from types import SimpleNamespace
from unittest import mock

from nautobot.apps.testing import TestCase

from nautobot_golden_config_extension_yang import compiled


class FakeSchema:  # pylint: disable=too-few-public-methods
    """Stands in for a libyang context and records whether it was closed."""

    def __init__(self, name):
        self.name = name
        self.closed = False

    def close(self):
        """Mark the schema closed."""
        self.closed = True


def schema_set(index):
    """A stand-in SchemaSet: the cache reads only its key fields."""
    return SimpleNamespace(pk=index, fingerprint=f"{index}" * 64)


@mock.patch("nautobot_golden_config_extension_yang.compiled.compile_schema_set", side_effect=lambda s: FakeSchema(s.pk))
class TestCompiledCache(TestCase):
    """Each SchemaSet is compiled once, the oldest is closed past the limit, and a closed entry is never reused."""

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)

    def test_schema_is_compiled_once(self, compile_schema_set):
        with compiled.using_schema(schema_set(1)) as first:
            pass
        with compiled.using_schema(schema_set(1)) as second:
            pass
        self.assertIs(first, second)
        compile_schema_set.assert_called_once()

    def test_oldest_schema_is_closed_past_the_limit(self, _compile):
        with compiled.using_schema(schema_set(0)) as oldest:
            pass
        for index in range(1, compiled.MAX_CACHED + 1):
            with compiled.using_schema(schema_set(index)):
                pass
        self.assertTrue(oldest.closed)
        self.assertEqual(len(compiled._entries), compiled.MAX_CACHED)  # pylint: disable=protected-access

    def test_waiting_thread_skips_an_entry_closed_meanwhile(self, _compile):
        with compiled.using_schema(schema_set(1)):
            pass
        key = (1, "1" * 64)
        entry = compiled._entries[key]  # pylint: disable=protected-access
        used = []

        def use():
            with compiled.using_schema(schema_set(1)) as schema:
                used.append(schema)

        with entry.lock:
            worker = threading.Thread(target=use)
            worker.start()
            # Let the worker find the entry and wait on its lock, then evict the entry as another thread would.
            time.sleep(0.2)
            with compiled._registry:  # pylint: disable=protected-access
                compiled._entries.pop(key)  # pylint: disable=protected-access
            entry.closed = True
            entry.compiled.close()
            entry.compiled = None
        worker.join(timeout=5)
        self.assertEqual(len(used), 1)
        schema = used[0]
        self.assertFalse(schema.closed)
        self.assertIs(compiled._entries[key].compiled, schema)  # pylint: disable=protected-access
