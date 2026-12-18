import gzip
import json
import unittest
from pathlib import Path

from yang_adapters import discovery
from yang_adapters.types import DiscoveredModule, DiscoveredModules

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


# An RFC 7895 reply as a RESTCONF server without RFC 8525 sends it (modeled on SONiC's mgmt-framework).
MODULES_STATE = b"""<modules-state xmlns="urn:ietf:params:xml:ns:yang:ietf-yang-library">
  <module-set-id>1.0.0</module-set-id>
  <module>
    <name>openconfig-interfaces</name>
    <revision>2021-04-06</revision>
    <schema>https://192.0.2.1:443/models/yang/openconfig-interfaces.yang</schema>
    <namespace>http://openconfig.net/yang/interfaces</namespace>
    <deviation><name>sonic-interfaces-deviation</name><revision>2023-01-01</revision></deviation>
    <conformance-type>implement</conformance-type>
  </module>
  <module>
    <name>sonic-acl</name>
    <revision>2019-11-15</revision>
    <schema>https://192.0.2.1:443/models/yang/sonic-acl.yang</schema>
    <namespace>http://github.com/sonic-net/sonic-acl</namespace>
    <feature>counters</feature>
    <conformance-type>implement</conformance-type>
    <submodule>
      <name>sonic-acl-common</name>
      <revision>2019-11-15</revision>
      <schema>https://192.0.2.1:443/models/yang/sonic-acl-common.yang</schema>
    </submodule>
  </module>
  <module>
    <name>ietf-inet-types</name>
    <revision>2013-07-15</revision>
    <namespace>urn:ietf:params:xml:ns:yang:ietf-inet-types</namespace>
    <conformance-type>import</conformance-type>
  </module>
</modules-state>"""

# NETCONF hello capabilities of a server without ietf-yang-library (modeled on Arista EOS).
HELLO = [
    "urn:ietf:params:netconf:base:1.1",
    "urn:ietf:params:netconf:capability:candidate:1.0",
    "http://openconfig.net/yang/interfaces?module=openconfig-interfaces&revision=2021-04-06"
    "&deviations=arista-intf-deviations",
    "http://arista.com/yang/openconfig/interfaces/deviations?module=arista-intf-deviations&revision=2023-06-01",
    "urn:ietf:params:xml:ns:yang:ietf-netconf-monitoring?module=ietf-netconf-monitoring&amp;revision=2010-10-04",
    "http://openconfig.net/yang/system?module=openconfig-system&revision=2022-12-20&features=ntp,radius",
]


class TestModulesState(unittest.TestCase):
    def test_modules_features_deviations_and_import_only(self):
        discovered = discovery.parse_modules_state(MODULES_STATE, ["urn:ietf:params:netconf:capability:candidate:1.0"])
        self.assertEqual(
            discovered.modules,
            (
                DiscoveredModule(
                    name="openconfig-interfaces",
                    revision="2021-04-06",
                    namespace="http://openconfig.net/yang/interfaces",
                    deviations=("sonic-interfaces-deviation",),
                ),
                DiscoveredModule(
                    name="sonic-acl",
                    revision="2019-11-15",
                    namespace="http://github.com/sonic-net/sonic-acl",
                    features=("counters",),
                ),
                DiscoveredModule(
                    name="ietf-inet-types",
                    revision="2013-07-15",
                    namespace="urn:ietf:params:xml:ns:yang:ietf-inet-types",
                    import_only=True,
                ),
            ),
        )
        self.assertEqual(
            discovered.server_info,
            {
                "inventory": "modules-state",
                "module_set_id": "1.0.0",
                "capabilities": "urn:ietf:params:netconf:capability:candidate:1.0",
            },
        )

    def test_modules_state_inside_a_data_reply(self):
        reply = b'<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">' + MODULES_STATE + b"</data>"
        self.assertEqual(len(discovery.parse_modules_state(reply).modules), 3)

    def test_reply_without_modules_state_is_refused(self):
        with self.assertRaisesRegex(ValueError, "modules-state"):
            discovery.parse_modules_state(b'<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"/>')


class TestNetconfHello(unittest.TestCase):
    def test_module_capabilities_become_modules(self):
        discovered = discovery.parse_netconf_hello(HELLO)
        names = {module.name: module for module in discovered.modules}
        self.assertEqual(
            sorted(names),
            ["arista-intf-deviations", "ietf-netconf-monitoring", "openconfig-interfaces", "openconfig-system"],
        )
        self.assertEqual(
            names["openconfig-interfaces"],
            DiscoveredModule(
                name="openconfig-interfaces",
                revision="2021-04-06",
                namespace="http://openconfig.net/yang/interfaces",
                deviations=("arista-intf-deviations",),
            ),
        )
        self.assertEqual(names["openconfig-system"].features, ("ntp", "radius"))
        # An escaped `&amp;` separates parameters too.
        self.assertEqual(names["ietf-netconf-monitoring"].revision, "2010-10-04")
        self.assertEqual(discovered.server_info["inventory"], "hello")
        self.assertIn("urn:ietf:params:netconf:capability:candidate:1.0", discovered.server_info["capabilities"])

    def test_hello_without_modules_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no modules"):
            discovery.parse_netconf_hello(["urn:ietf:params:netconf:base:1.1"])


class TestSourceLocations(unittest.TestCase):
    def test_schema_urls_of_modules_and_submodules(self):
        self.assertEqual(
            discovery.source_locations(MODULES_STATE),
            {
                ("openconfig-interfaces", "2021-04-06"): "https://192.0.2.1:443/models/yang/openconfig-interfaces.yang",
                ("sonic-acl", "2019-11-15"): "https://192.0.2.1:443/models/yang/sonic-acl.yang",
                ("sonic-acl-common", "2019-11-15"): "https://192.0.2.1:443/models/yang/sonic-acl-common.yang",
            },
        )

    def test_yang_library_location_leaves(self):
        reply = b"""<yang-library xmlns="urn:ietf:params:xml:ns:yang:ietf-yang-library">
          <module-set><name>all</name>
            <module><name>a</name><revision>2020-01-01</revision><location>https://192.0.2.1/a.yang</location></module>
            <module><name>b</name></module>
          </module-set>
        </yang-library>"""
        self.assertEqual(discovery.source_locations(reply), {("a", "2020-01-01"): "https://192.0.2.1/a.yang"})

    def test_srlinux_locations_are_files_on_the_device(self):
        # These cannot be fetched; the RESTCONF adapter fetches only https URLs on the device.
        locations = discovery.source_locations(_yang_library(VERSIONS[-1]))
        self.assertTrue(locations)
        self.assertTrue(all(url.startswith("file:///") for url in locations.values()))


# The same modules-state as RFC 7951 JSON, as SONiC's RESTCONF server sends it.
MODULES_STATE_JSON = json.dumps(
    {
        "ietf-yang-library:modules-state": {
            "module-set-id": "1.0.0",
            "module": [
                {
                    "name": "openconfig-interfaces",
                    "revision": "2021-04-06",
                    "schema": "https://192.0.2.1:443/models/yang/openconfig-interfaces.yang",
                    "namespace": "http://openconfig.net/yang/interfaces",
                    "deviation": [{"name": "sonic-interfaces-deviation", "revision": "2023-01-01"}],
                    "conformance-type": "implement",
                },
                {
                    "name": "sonic-acl",
                    "revision": "2019-11-15",
                    "schema": "https://192.0.2.1:443/models/yang/sonic-acl.yang",
                    "namespace": "http://github.com/sonic-net/sonic-acl",
                    "feature": ["counters"],
                    "conformance-type": "implement",
                    "submodule": [
                        {
                            "name": "sonic-acl-common",
                            "revision": "2019-11-15",
                            "schema": "https://192.0.2.1:443/models/yang/sonic-acl-common.yang",
                        }
                    ],
                },
                {
                    "name": "ietf-inet-types",
                    "revision": "2013-07-15",
                    "namespace": "urn:ietf:params:xml:ns:yang:ietf-inet-types",
                    "conformance-type": "import",
                },
            ],
        }
    }
).encode()


class TestLibraryXml(unittest.TestCase):
    def test_json_and_xml_replies_give_the_same_inventory_and_sources(self):
        from_json = discovery.library_xml(MODULES_STATE_JSON)
        self.assertEqual(discovery.parse_modules_state(from_json), discovery.parse_modules_state(MODULES_STATE))
        self.assertEqual(discovery.source_locations(from_json), discovery.source_locations(MODULES_STATE))

    def test_xml_reply_is_unchanged(self):
        self.assertIs(discovery.library_xml(MODULES_STATE), MODULES_STATE)
