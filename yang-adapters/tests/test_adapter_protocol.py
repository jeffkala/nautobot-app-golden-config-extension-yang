import unittest

from yang_adapters.adapters import Adapter, DiscoveredModules, RawResponse, SetResult


class _FakeAdapter:
    protocol = "gnmi"

    def discover(self):
        return DiscoveredModules(protocol="gnmi", modules=())

    def fetch_schema(self, name, revision):
        return None

    def get_config(self, paths):
        return RawResponse(encoding="json_ietf", data=b"{}")

    def set_config(self, changes, dry_run=True):
        return SetResult(dry_run=dry_run, payload="")


class _IncompleteAdapter:
    protocol = "netconf"

    def discover(self):
        return DiscoveredModules(protocol="netconf", modules=())


class AdapterProtocolTest(unittest.TestCase):
    def test_class_with_all_methods_satisfies_adapter(self):
        self.assertIsInstance(_FakeAdapter(), Adapter)

    def test_class_missing_methods_does_not_satisfy_adapter(self):
        self.assertNotIsInstance(_IncompleteAdapter(), Adapter)
