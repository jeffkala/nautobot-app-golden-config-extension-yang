import unittest

from lxml import etree
from yang_adapters import paths

NAMESPACES = {
    "srl_nokia-system": "urn:nokia.com:srlinux:general:system",
    "srl_nokia-ntp": "urn:nokia.com:srlinux:linux:ntp",
    "openconfig-system": "http://openconfig.net/yang/system",
}


class TestParse(unittest.TestCase):
    def test_module_carries_forward(self):
        segments = paths.parse("srl_nokia-system:system/srl_nokia-ntp:ntp/server[address=192.0.2.1]")
        self.assertEqual(
            segments,
            (
                paths.Segment("srl_nokia-system", "system"),
                paths.Segment("srl_nokia-ntp", "ntp"),
                paths.Segment("srl_nokia-ntp", "server", (("address", "192.0.2.1"),)),
            ),
        )

    def test_slash_inside_key(self):
        segment = paths.parse("m:routes/route[prefix=10.0.0.0/8][vrf=a]")[-1]
        self.assertEqual(segment.keys, (("prefix", "10.0.0.0/8"), ("vrf", "a")))

    def test_invalid_paths(self):
        for bad in ("", "/", "system/ntp", "m:a/b[k]", "m:a/b[k=v", "m:a/b]", "m:a//b"):
            with self.subTest(path=bad), self.assertRaises(paths.PathError):
                paths.parse(bad)


class TestKeyless(unittest.TestCase):
    def test_keys_dropped_and_modules_named_where_they_change(self):
        self.assertEqual(
            paths.keyless("a:system/b:aaa/server-group[name=x/y]/server[address=1]/a:port"),
            "a:system/b:aaa/server-group/server/a:port",
        )


class TestGnmi(unittest.TestCase):
    def test_native_path_has_no_origin(self):
        self.assertEqual(paths.to_gnmi("srl_nokia-system:system/srl_nokia-ntp:ntp"), "/system/ntp")

    def test_openconfig_origin(self):
        self.assertEqual(
            paths.to_gnmi("openconfig-system:system/config/login-banner"), "openconfig:/system/config/login-banner"
        )

    def test_origin_override_and_keys(self):
        path = "openconfig-system:system/ntp/servers/server[address=192.0.2.1]"
        self.assertEqual(paths.to_gnmi(path, origin=""), "/system/ntp/servers/server[address=192.0.2.1]")
        self.assertEqual(paths.to_gnmi(path, origin="rfc7951"), "rfc7951:/system/ntp/servers/server[address=192.0.2.1]")


class TestNetconfSubtree(unittest.TestCase):
    def test_namespaces_change_with_module(self):
        subtree = paths.to_netconf_subtree(["srl_nokia-system:system/srl_nokia-ntp:ntp"], NAMESPACES)
        self.assertEqual(
            subtree,
            '<system xmlns="urn:nokia.com:srlinux:general:system"><ntp xmlns="urn:nokia.com:srlinux:linux:ntp"/></system>',
        )

    def test_paths_merge_and_keys_become_content_matches(self):
        subtree = paths.to_netconf_subtree(
            [
                "openconfig-system:system/config/login-banner",
                "openconfig-system:system/ntp/servers/server[address=192.0.2.1]",
                "openconfig-system:system/config",
            ],
            NAMESPACES,
        )
        self.assertEqual(
            subtree,
            '<system xmlns="http://openconfig.net/yang/system"><config/>'
            "<ntp><servers><server><address>192.0.2.1</address></server></servers></ntp></system>",
        )

    def test_values_are_escaped(self):
        subtree = paths.to_netconf_subtree(["openconfig-system:system/x[name=a<b&c]"], NAMESPACES)
        self.assertEqual(etree.fromstring(subtree).findtext(".//{*}name"), "a<b&c")

    def test_unknown_module(self):
        with self.assertRaises(paths.PathError):
            paths.to_netconf_subtree(["nope:system"], NAMESPACES)
