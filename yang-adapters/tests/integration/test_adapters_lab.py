import json
import os
import unittest

from lxml import etree
from yang_adapters.adapters import GnmiAdapter, NetconfAdapter

from tests.integration import GNMI_TRUST, NETCONF_TRUST

LAB_NODES = {"srl1": "172.24.24.11", "srl2": "172.24.24.12"}
BANNER = "openconfig-system:system/config/login-banner"
NATIVE_NTP = "srl_nokia-system:system/srl_nokia-ntp:ntp"


@unittest.skipUnless(os.getenv("GC_EXTENSION_YANG_LAB") == "1", "Set GC_EXTENSION_YANG_LAB=1 to run lab tests.")
class LabAdapterTest(unittest.TestCase):
    """Read-only calls against the SR Linux lab nodes."""

    @classmethod
    def setUpClass(cls):
        cls.credentials = (os.environ["NAUTOBOT_YANG_LAB_USERNAME"], os.environ["NAUTOBOT_YANG_LAB_PASSWORD"])

    def test_gnmi(self):
        for node, host in LAB_NODES.items():
            with self.subTest(node=node):
                adapter = GnmiAdapter(host, *self.credentials, **GNMI_TRUST)
                names = {module.name for module in adapter.discover().modules}
                self.assertIn("openconfig-system", names)
                response = json.loads(adapter.get_config([BANNER]).data)
                self.assertIn("SR Linux", json.dumps(response))

    def test_netconf(self):
        for node, host in LAB_NODES.items():
            with self.subTest(node=node):
                adapter = NetconfAdapter(host, *self.credentials, **NETCONF_TRUST)
                discovered = adapter.discover()
                self.assertIn("srl_nokia-ntp", {module.name for module in discovered.modules})
                self.assertIn("module srl_nokia-ntp", adapter.fetch_schema("srl_nokia-ntp", None))
                data = etree.fromstring(adapter.get_config([BANNER, NATIVE_NTP]).data)
                self.assertIn("SR Linux", data.findtext(".//{http://openconfig.net/yang/system}login-banner"))

    def test_both_protocols_see_the_same_release(self):
        for node, host in LAB_NODES.items():
            with self.subTest(node=node):
                gnmi = {
                    m.name: m.revision for m in GnmiAdapter(host, *self.credentials, **GNMI_TRUST).discover().modules
                }
                netconf = {
                    m.name: m.revision
                    for m in NetconfAdapter(host, *self.credentials, **NETCONF_TRUST).discover().modules
                }
                shared = gnmi.keys() & netconf.keys()
                self.assertGreater(len(shared), 100)
                self.assertEqual({n: gnmi[n] for n in shared}, {n: netconf[n] for n in shared})
