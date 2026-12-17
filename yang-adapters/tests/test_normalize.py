"""Golden tests for normalization: the same configuration as NETCONF XML and gNMI JSON_IETF normalizes the same."""

import json
import unittest

from yang_adapters import normalize, paths, schema
from yang_adapters.types import RawResponse

SYS = """module lab-sys { yang-version 1.1; namespace "urn:lab:sys"; prefix sys;
  revision 2024-01-01;
  container system {
    leaf hostname { type string; }
    leaf mtu { type uint16; default 1500; }
    leaf uptime { type uint32; config false; }
    container ntp {
      leaf enabled { type boolean; default false; }
      list server { key address;
        leaf address { type string; }
        leaf prefer { type boolean; default false; }
        leaf reachable { type boolean; config false; } }
      leaf-list peer { type string; } }
    list acl-entry { key seq; ordered-by user; leaf seq { type uint32; } leaf action { type string; } }
  } }"""
LOG = """module lab-log { yang-version 1.1; namespace "urn:lab:log"; prefix log;
  import lab-sys { prefix sys; } revision 2024-01-01;
  augment "/sys:system" { container logging { list buffer { key name; leaf name { type string; }
    leaf size { type uint32; } } } } }"""

# One configuration, as a NETCONF <get-config> reply and as a gNMI GetResponse. Lists and leaf-lists arrive
# out of order, defaults are set explicitly, a state leaf is present, and a module outside the schema is too.
NETCONF = """<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">
  <system xmlns="urn:lab:sys">
    <hostname>leaf1</hostname><mtu>1500</mtu><uptime>42</uptime>
    <ntp>
      <enabled>true</enabled>
      <server><address>192.0.2.2</address><prefer>false</prefer><reachable>true</reachable></server>
      <server><address>192.0.2.1</address><prefer>true</prefer></server>
      <peer>b</peer><peer>a</peer>
    </ntp>
    <acl-entry><seq>20</seq><action>deny</action></acl-entry>
    <acl-entry><seq>10</seq><action>permit</action></acl-entry>
    <logging xmlns="urn:lab:log"><buffer><name>messages</name><size>100</size></buffer></logging>
  </system>
  <other xmlns="urn:vendor:other"><x>1</x></other>
</data>"""
GNMI = {
    "notification": [
        {
            "timestamp": 1,
            "origin": "",
            "update": [
                {
                    # SR Linux leaves the first element of OpenConfig-style paths unqualified.
                    "path": "system",
                    "val": {
                        "hostname": "leaf1",
                        "mtu": 1500,
                        "uptime": 42,
                        "ntp": {
                            "enabled": True,
                            "server": [
                                {"address": "192.0.2.1", "prefer": True},
                                {"address": "192.0.2.2", "prefer": False, "reachable": True},
                            ],
                            "peer": ["a", "b"],
                        },
                        "acl-entry": [{"seq": 20, "action": "deny"}, {"seq": 10, "action": "permit"}],
                    },
                },
                {"path": "lab-sys:system/lab-log:logging", "val": {"buffer": [{"name": "messages", "size": "100"}]}},
            ],
        }
    ]
}
EXPECTED = {
    "lab-sys:system": {
        "hostname": "leaf1",
        "ntp": {
            "enabled": True,
            "server": [{"address": "192.0.2.1", "prefer": True}, {"address": "192.0.2.2"}],
            "peer": ["a", "b"],
        },
        # ordered-by user: the device's order is kept.
        "acl-entry": [{"seq": 20, "action": "deny"}, {"seq": 10, "action": "permit"}],
        "lab-log:logging": {"buffer": [{"name": "messages", "size": 100}]},
    }
}
REQUESTED = ["lab-sys:system", "lab-sys:system/lab-log:logging"]


class NormalizeTest(unittest.TestCase):
    def setUp(self):
        self.compiled = schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []})
        self.addCleanup(self.compiled.close)
        self.assertTrue(self.compiled.ok, self.compiled.errors)

    def tree(self, encoding):
        if encoding == "xml":
            response = RawResponse("xml", NETCONF.encode())
        else:
            response = RawResponse("json_ietf", json.dumps(GNMI).encode())
        return normalize.response_tree(self.compiled, response, REQUESTED)

    def test_xml_and_json_ietf_normalize_identically(self):
        trees = {encoding: self.tree(encoding) for encoding in ("xml", "json_ietf")}
        self.assertEqual(trees["xml"], trees["json_ietf"])

    def test_each_rule(self):
        """Lists by key, leaf-lists by value, user order kept, defaults stripped, state and unknown modules gone."""
        for encoding in ("xml", "json_ietf"):
            with self.subTest(encoding=encoding):
                self.assertEqual(normalize.normalize_tree(self.compiled, self.tree(encoding)), EXPECTED)

    def test_defaults_are_kept_when_asked(self):
        tree = normalize.normalize_tree(self.compiled, self.tree("xml"), strip_defaults=False)
        self.assertEqual(tree["lab-sys:system"]["mtu"], 1500)
        self.assertEqual(tree["lab-sys:system"]["ntp"]["server"][1], {"address": "192.0.2.2", "prefer": False})

    def test_intended_document_normalizes_like_the_backup(self):
        intended = {
            "lab-sys:ntp": {
                "peer": ["b", "a"],
                "server": [{"address": "192.0.2.2"}, {"address": "192.0.2.1", "prefer": True}],
                "enabled": True,
            }
        }
        path = "lab-sys:system/ntp"
        backup = normalize.extract(normalize.normalize_tree(self.compiled, self.tree("json_ietf")), path)
        self.assertEqual(normalize.normalize_document(self.compiled, intended, path), backup)

    def test_empty_reply_is_an_empty_tree(self):
        for response in (
            RawResponse("xml", b'<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"/>'),
            RawResponse("json_ietf", json.dumps({"notification": [{"timestamp": 1}]}).encode()),
        ):
            with self.subTest(encoding=response.encoding):
                self.assertEqual(normalize.response_tree(self.compiled, response, REQUESTED), {})

    def test_invalid_value_raises(self):
        with self.assertRaises(normalize.NormalizeError):
            normalize.normalize_tree(self.compiled, {"lab-sys:system": {"mtu": "not a number"}})


# One configuration as separate replies, one per requested path: the hostname and two entries of one list.
PER_PATH = [
    "lab-sys:system/hostname",
    "lab-sys:system/ntp/server[address=192.0.2.1]",
    "lab-sys:system/ntp/server[address=192.0.2.2]",
]
PER_PATH_XML = (
    "<replies>"
    '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><system xmlns="urn:lab:sys"><hostname>leaf1</hostname>'
    "</system></data>"
    '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><system xmlns="urn:lab:sys"><ntp><server>'
    "<address>192.0.2.1</address><prefer>true</prefer></server></ntp></system></data>"
    '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"><system xmlns="urn:lab:sys"><ntp><server>'
    "<address>192.0.2.2</address></server></ntp></system></data>"
    "</replies>"
)
PER_PATH_GNMI = {
    "notification": [
        {"timestamp": 1, "update": [{"path": "lab-sys:system/hostname", "val": "leaf1"}]},
        {"timestamp": 1, "update": [{"path": "lab-sys:system/ntp/server[address=192.0.2.1]", "val": {"prefer": True}}]},
        {"timestamp": 1, "update": [{"path": "lab-sys:system/ntp/server[address=192.0.2.2]", "val": {}}]},
    ]
}
PER_PATH_RESTCONF = [
    {"lab-sys:system": {"hostname": "leaf1"}},
    {"lab-sys:system": {"ntp": {"server": [{"address": "192.0.2.1", "prefer": True}]}}},
    {"lab-sys:system": {"ntp": {"server": [{"address": "192.0.2.2"}]}}},
]
PER_PATH_EXPECTED = {
    "lab-sys:system": {
        "hostname": "leaf1",
        "ntp": {"server": [{"address": "192.0.2.1", "prefer": True}, {"address": "192.0.2.2"}]},
    }
}


class PerPathRepliesTest(unittest.TestCase):
    """Replies to separate paths merge against the schema: entries of one list from different replies all stay."""

    def setUp(self):
        self.compiled = schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []})
        self.addCleanup(self.compiled.close)

    def test_every_encoding_merges_to_the_same_tree(self):
        for response in (
            RawResponse("xml", PER_PATH_XML.encode()),
            RawResponse("json_ietf", json.dumps(PER_PATH_GNMI).encode()),
            RawResponse("json", json.dumps(PER_PATH_RESTCONF).encode()),
        ):
            with self.subTest(encoding=response.encoding):
                tree = normalize.response_tree(self.compiled, response, PER_PATH)
                self.assertEqual(normalize.normalize_tree(self.compiled, tree), PER_PATH_EXPECTED)

    def test_replies_without_data_are_skipped(self):
        empty = '<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"/>'
        response = RawResponse("xml", f"<replies>{empty}{empty}</replies>".encode())
        self.assertEqual(normalize.response_tree(self.compiled, response, PER_PATH), {})


class PathDocumentTest(unittest.TestCase):
    TREE = EXPECTED

    def test_extract(self):
        cases = (
            ("lab-sys:system/hostname", {"lab-sys:hostname": "leaf1"}),
            ("lab-sys:system/lab-log:logging", {"lab-log:logging": EXPECTED["lab-sys:system"]["lab-log:logging"]}),
            ("lab-sys:system/ntp/server[address=192.0.2.2]", {"lab-sys:server": [{"address": "192.0.2.2"}]}),
            ("lab-sys:system/ntp/server[address=192.0.2.9]", {}),
            ("lab-sys:system/missing", {}),
        )
        for path, expected in cases:
            with self.subTest(path=path):
                self.assertEqual(normalize.extract(self.TREE, path), expected)

    def test_embed_inverts_extract(self):
        for path in ("lab-sys:system/ntp", "lab-sys:system/lab-log:logging/buffer[name=messages]"):
            with self.subTest(path=path):
                document = normalize.extract(self.TREE, path)
                self.assertEqual(normalize.extract(normalize.embed(document, path), path), document)

    def test_list_without_keys_before_target_is_rejected(self):
        with self.assertRaises(paths.PathError):
            normalize.extract(self.TREE, "lab-sys:system/acl-entry/action")


class RestconfPathTest(unittest.TestCase):
    def test_translation(self):
        with schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []}) as compiled:
            cases = (
                ("/restconf/data/lab-sys:system/ntp", "lab-sys:system/ntp"),
                ("/data/lab-sys:system/lab-log:logging", "lab-sys:system/lab-log:logging"),
                (
                    "/restconf/data/lab-sys:system/ntp/server=2001%3Adb8%3A%3A1",
                    "lab-sys:system/ntp/server[address=2001:db8::1]",
                ),
            )
            for restconf, canonical in cases:
                with self.subTest(restconf=restconf):
                    self.assertEqual(normalize.restconf_to_canonical(compiled, restconf), canonical)
            for bad in ("/restconf/data/system", "/restconf/data/lab-sys:system/hostname=x"):
                with self.subTest(bad=bad), self.assertRaises(paths.PathError):
                    normalize.restconf_to_canonical(compiled, bad)

    def test_require_in_schema(self):
        with schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []}) as compiled:
            normalize.require_in_schema(compiled, "lab-sys:system/ntp/server[address=192.0.2.1]/prefer")
            normalize.require_in_schema(compiled, "lab-sys:system/lab-log:logging")
            for outside in ("lab-other:settings", "lab-sys:system/nope"):
                with (
                    self.subTest(outside=outside),
                    self.assertRaisesRegex(paths.PathError, "not in the compiled schema"),
                ):
                    normalize.require_in_schema(compiled, outside)


OC = """module openconfig-lab { yang-version 1.1; namespace "urn:oc:lab"; prefix oc;
  revision 2024-01-01; container system { leaf banner { type string; } } }"""


class GnmiOriginTest(unittest.TestCase):
    def test_same_top_node_in_two_origins_stays_apart(self):
        reply = {
            "notification": [
                {"origin": "openconfig", "update": [{"path": "system", "val": {"banner": "authorized"}}]},
                {"origin": "", "update": [{"path": "system/hostname", "val": "leaf1"}]},
            ]
        }
        requested = ["openconfig-lab:system/banner", "lab-sys:system/hostname"]
        with schema.compile_modules(
            {"lab-sys": SYS, "openconfig-lab": OC}, {"lab-sys": [], "openconfig-lab": []}
        ) as compiled:
            tree = normalize.response_tree(compiled, RawResponse("json_ietf", json.dumps(reply).encode()), requested)
        self.assertEqual(
            tree, {"lab-sys:system": {"hostname": "leaf1"}, "openconfig-lab:system": {"banner": "authorized"}}
        )


class DocumentOptionsTest(unittest.TestCase):
    def test_mask_secrets_compares_presence_only(self):
        backup = {"lab-sys:users": {"user": [{"name": "admin", "password": "$6$abc"}, {"name": "ops"}]}}
        intended = {"lab-sys:users": {"user": [{"name": "admin", "password": "plain"}, {"name": "ops"}]}}
        self.assertEqual(normalize.mask_secrets(backup), normalize.mask_secrets(intended))
        self.assertEqual(normalize.mask_secrets(backup)["lab-sys:users"]["user"][0]["password"], "<masked>")
        self.assertNotIn("password", normalize.mask_secrets(backup)["lab-sys:users"]["user"][1])

    def test_mask_secrets_with_custom_names(self):
        self.assertEqual(
            normalize.mask_secrets({"m:a": {"token": "x", "password": "y"}}, ["token"]),
            {"m:a": {"token": "<masked>", "password": "y"}},
        )

    def test_drop_paths(self):
        document = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "a", "iburst": True}, {"address": "b"}]}}
        cases = (
            (["server/iburst"], {"lab-sys:ntp": {"enabled": True, "server": [{"address": "a"}, {"address": "b"}]}}),
            (["enabled", "server"], {"lab-sys:ntp": {}}),
            (
                ["lab-sys:server[address=a]/iburst"],
                {"lab-sys:ntp": {"enabled": True, "server": [{"address": "a"}, {"address": "b"}]}},
            ),
            ([], document),
        )
        for relative_paths, expected in cases:
            with self.subTest(relative_paths=relative_paths):
                self.assertEqual(normalize.drop_paths(document, relative_paths), expected)

    def test_canonical_to_restconf_round_trips(self):
        with schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []}) as compiled:
            for canonical in (
                "lab-sys:system/ntp",
                "lab-sys:system/lab-log:logging/buffer[name=messages]",
                "lab-sys:system/ntp/server[address=2001:db8::1]",
            ):
                with self.subTest(canonical=canonical):
                    restconf = normalize.canonical_to_restconf(canonical)
                    self.assertTrue(restconf.startswith("/restconf/data/lab-sys:system"))
                    self.assertEqual(normalize.restconf_to_canonical(compiled, restconf), canonical)
