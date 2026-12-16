import gzip
import json
import unittest
from pathlib import Path

from yang_adapters import discovery
from yang_adapters.adapters.base import DiscoveredModule, DiscoveredModules

FIXTURES = Path(__file__).parent / "fixtures" / "srlinux"
VERSIONS = ("25.10.5", "26.7.2")


def _yang_library(version):
    return gzip.decompress((FIXTURES / version / "netconf" / "yang_library.xml.gz").read_bytes())


def _capabilities(version):
    return json.loads((FIXTURES / version / "gnmi" / "capabilities.json").read_text())


class TestGnmiCapabilities(unittest.TestCase):
    def test_srlinux_capabilities(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                discovered = discovery.parse_gnmi_capabilities(_capabilities(version))
                self.assertEqual(discovered.protocol, "gnmi")
                self.assertEqual(len(discovered.modules), len(_capabilities(version)["supported_models"]))
                self.assertEqual(discovered.server_info["encodings"], "ascii,json_ietf,proto")
                names = {module.name: module for module in discovered.modules}
                self.assertIn("openconfig-system", names)
                self.assertEqual(names["openconfig-aaa"].namespace, "http://openconfig.net/yang/aaa")
                self.assertTrue(all(":" not in module.name for module in discovered.modules))

    def test_name_without_namespace(self):
        discovered = discovery.parse_gnmi_capabilities({"supported_models": [{"name": "ietf-interfaces"}]})
        self.assertEqual(discovered.modules, (DiscoveredModule(name="ietf-interfaces"),))


class TestYangLibrary(unittest.TestCase):
    def test_srlinux_running_module_set(self):
        for version in VERSIONS:
            with self.subTest(version=version):
                discovered = discovery.parse_yang_library(_yang_library(version), ["urn:ietf:params:netconf:base:1.1"])
                self.assertEqual(discovered.protocol, "netconf")
                names = {module.name: module for module in discovered.modules}
                self.assertEqual(names["srl_nokia-ntp"].namespace, "urn:nokia.com:srlinux:linux:ntp")
                self.assertFalse(names["srl_nokia-ntp"].import_only)
                self.assertIn("candidate", names["ietf-netconf"].features)
                self.assertIn("ietf-srl-deviations", names["ietf-netconf"].deviations)
                self.assertTrue(any(module.import_only for module in discovered.modules))
                self.assertTrue(discovered.server_info["content_id"])
                self.assertEqual(discovered.server_info["capabilities"], "")

    def test_revisions_differ_between_releases(self):
        old, new = (
            {module.name: module.revision for module in discovery.parse_yang_library(_yang_library(v)).modules}
            for v in VERSIONS
        )
        self.assertTrue(any(old[name] != new[name] for name in old.keys() & new.keys()))

    def test_missing_yang_library(self):
        with self.assertRaises(ValueError):
            discovery.parse_yang_library("<data xmlns='urn:ietf:params:xml:ns:netconf:base:1.0'/>")

    def test_running_datastore_not_mapped(self):
        xml = (
            f"<yang-library xmlns='{discovery.YANG_LIBRARY_NS}'><module-set><name>a</name></module-set></yang-library>"
        )
        with self.assertRaises(ValueError):
            discovery.parse_yang_library(xml)

    def test_entities_are_not_expanded(self):
        xml = (
            '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]>'
            f"<yang-library xmlns='{discovery.YANG_LIBRARY_NS}'>"
            "<module-set><name>s</name><module><name>m&e;</name></module></module-set>"
            "<schema><name>c</name><module-set>s</module-set></schema>"
            "<datastore><name>ds:running</name><schema>c</schema></datastore></yang-library>"
        )
        self.assertNotIn("root:", discovery.parse_yang_library(xml).modules[0].name)


class TestFingerprint(unittest.TestCase):
    def test_stable_and_order_independent(self):
        modules = (DiscoveredModule("a", "2024-01-01"), DiscoveredModule("b", "2024-02-02", features=("f",)))
        first = discovery.fingerprint(DiscoveredModules("netconf", modules))
        second = discovery.fingerprint(DiscoveredModules("netconf", tuple(reversed(modules)), {"content_id": "x"}))
        self.assertEqual(first, second)

    def test_changes_with_revision_feature_and_protocol(self):
        base = DiscoveredModules("netconf", (DiscoveredModule("a", "2024-01-01"),))
        variants = (
            DiscoveredModules("netconf", (DiscoveredModule("a", "2024-06-01"),)),
            DiscoveredModules("netconf", (DiscoveredModule("a", "2024-01-01", features=("f",)),)),
            DiscoveredModules("gnmi", (DiscoveredModule("a", "2024-01-01"),)),
        )
        for variant in variants:
            self.assertNotEqual(discovery.fingerprint(base), discovery.fingerprint(variant))

    def test_srlinux_releases_differ(self):
        prints = {discovery.fingerprint(discovery.parse_yang_library(_yang_library(v))) for v in VERSIONS}
        self.assertEqual(len(prints), 2)
