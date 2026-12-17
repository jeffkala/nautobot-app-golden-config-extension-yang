"""Readable validation errors for intended documents."""

import unittest

from yang_adapters import messages, normalize, schema

TYPES = """module lab-types { yang-version 1.1; namespace "urn:lab:types"; prefix t; revision 2024-01-01;
  typedef ipv4-address { type string { pattern '(([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])\\.){3}([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])'; } }
  typedef ipv6-address { type string { pattern '[0-9a-fA-F:]+'; } }
  typedef ip-address { type union { type ipv4-address; type ipv6-address; } } }"""
SYS = """module lab-sys { yang-version 1.1; namespace "urn:lab:sys"; prefix sys;
  import lab-types { prefix t; } revision 2024-01-01;
  container system {
    leaf hostname { type string { pattern "[a-z][a-z0-9-]*"; length "1..10"; } }
    leaf mtu { type uint16 { range "68..9216"; } }
    leaf uptime { type uint32; config false; }
    leaf mode { type enumeration { enum strict; enum loose; } }
    container ntp { list server { key address; leaf address { type t:ip-address; } leaf prefer { type boolean; } } } } }"""


class DescribeTest(unittest.TestCase):
    def setUp(self):
        self.compiled = schema.compile_modules({"lab-types": TYPES, "lab-sys": SYS}, {"lab-types": [], "lab-sys": []})
        self.addCleanup(self.compiled.close)

    def test_messages_for_common_mistakes(self):
        cases = (
            (
                {"lab-sys:ntp": {"server": [{"address": "10.0.0.999"}]}},
                'leaf `address` under `/system/ntp/server`: expected ip-address, got "10.0.0.999".',
            ),
            (
                {"lab-sys:ntp": {"server": [{"address": "10.0.0.1", "prefer": "yes"}]}},
                'leaf `prefer` under `/system/ntp/server[address=10.0.0.1]`: expected boolean, got "yes".',
            ),
            (
                {"lab-sys:ntp": {"server": [{"prefer": True}]}},
                "list `server` under `/system/ntp`: an entry is missing its key `address`.",
            ),
            (
                {"lab-sys:ntp": {"server": {"address": "10.0.0.1"}}},
                "list `server` under `/system/ntp`: give a list of entries, not a single object.",
            ),
        )
        for document, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(normalize.validate_document(self.compiled, document, "lab-sys:system/ntp"), [expected])

    def test_messages_for_leaf_constraints(self):
        cases = (
            ({"mtu": "big"}, 'leaf `mtu` under `/system`: expected uint16, got "big".'),
            ({"mtu": 20}, "leaf `mtu` under `/system`: 20 is out of range 68..9216."),
            (
                {"hostname": "Bad_Name"},
                'leaf `hostname` under `/system`: "Bad_Name" does not match the pattern `[a-z][a-z0-9-]*`.',
            ),
            (
                {"hostname": "abcdefghijklmnop"},
                'leaf `hostname` under `/system`: the length of "abcdefghijklmnop" is not allowed (allowed 1..10).',
            ),
            ({"mode": "fast"}, 'leaf `mode` under `/system`: expected one of strict, loose, got "fast".'),
            ({"uptime": 4}, "leaf `uptime` under `/system`: it is read-only state data and cannot be configured."),
            (
                {"hostnam": "a"},
                "`hostnam` is not part of `/system` in this YANG schema; check the spelling, or whether this software version supports it.",
            ),
        )
        for system, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(
                    normalize.validate_document(self.compiled, {"lab-sys:system": system}, "lab-sys:system"), [expected]
                )

    def test_valid_and_empty_documents(self):
        self.assertEqual(
            normalize.validate_document(self.compiled, {"lab-sys:system": {"mtu": 1500}}, "lab-sys:system"), []
        )
        self.assertEqual(normalize.validate_document(self.compiled, {}, "lab-sys:system"), [])

    def test_unknown_module_and_unparsed_text(self):
        self.assertEqual(
            messages.describe('failed to parse data tree: No module named "nope" in the context. (line 1)'),
            "`nope` is not a module of this YANG schema.",
        )
        self.assertEqual(messages.describe("something else"), "something else")
