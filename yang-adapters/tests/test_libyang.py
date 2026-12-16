import json
import unittest

import libyang

_MODULE = """
module lab-ntp {
  yang-version 1.1;
  namespace "urn:example:lab-ntp";
  prefix ln;
  container ntp {
    leaf enabled { type boolean; default false; }
    list server {
      key address;
      leaf address { type string; }
      leaf prefer { type boolean; }
    }
  }
}
"""

_XML = """
<ntp xmlns="urn:example:lab-ntp">
  <enabled>true</enabled>
  <server><address>192.0.2.1</address><prefer>true</prefer></server>
</ntp>
"""

_JSON_IETF = '{"lab-ntp:ntp": {"server": [{"address": "192.0.2.1", "prefer": true}], "enabled": true}}'


class LibyangEnvironmentTest(unittest.TestCase):
    """The libyang C library and Python bindings work in this environment (ADR-0002, ADR-0016)."""

    def setUp(self):
        self.ctx = libyang.Context()
        self.ctx.parse_module_str(_MODULE)

    def tearDown(self):
        self.ctx.destroy()

    def _to_rfc7951(self, data, fmt):
        tree = self.ctx.parse_data_mem(data, fmt, strict=True, no_state=True, validate_present=True)
        try:
            return json.loads(tree.print_mem("json", with_siblings=True))
        finally:
            tree.free()

    def test_xml_and_json_ietf_print_identical_rfc7951_json(self):
        self.assertEqual(self._to_rfc7951(_XML, "xml"), self._to_rfc7951(_JSON_IETF, "json"))

    def test_rfc7951_output_is_module_qualified(self):
        self.assertIn("lab-ntp:ntp", self._to_rfc7951(_XML, "xml"))

    def test_invalid_value_is_rejected(self):
        with self.assertRaises(libyang.LibyangError):
            self._to_rfc7951('{"lab-ntp:ntp": {"enabled": "yes"}}', "json")
