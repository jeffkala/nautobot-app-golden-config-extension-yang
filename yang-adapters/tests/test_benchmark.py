"""Test reading benchmark rules from a STIG XCCDF file."""

import unittest
from pathlib import Path

from yang_adapters import benchmark

FIXTURE = Path(__file__).parent / "fixtures" / "xccdf" / "network_device_stig.xml"


class TestParseXccdf(unittest.TestCase):
    """Each XCCDF rule becomes an id, title, severity, check, fix and suggested classification."""

    def test_rules_from_fixture(self):
        rules = benchmark.parse_xccdf(FIXTURE.read_bytes())
        self.assertEqual(
            [(rule.stig_id, rule.severity, rule.classification) for rule in rules],
            [
                ("TEST-ND-000010", "medium", benchmark.CONFIG),
                ("TEST-ND-000020", "high", benchmark.STATE),
                ("TEST-ND-000030", "low", benchmark.MANUAL),
            ],
        )
        lockout = rules[0]
        self.assertEqual(lockout.rule_id, "SV-200001r1_rule")
        self.assertTrue(lockout.title.startswith("The network device must enforce the limit"))
        self.assertIn("set / system aaa authentication password lockout-policy attempts 3", lockout.fix)
        self.assertIn("info / system aaa authentication password lockout-policy", lockout.check)

    def test_other_documents_are_rejected(self):
        for xml, message in (("<config/>", "got `config`"), ("<Benchmark>", "Not well-formed XML")):
            with self.subTest(xml=xml), self.assertRaisesRegex(ValueError, message):
                benchmark.parse_xccdf(xml)

    def test_external_entities_are_not_resolved(self):
        xml = (
            '<?xml version="1.0"?><!DOCTYPE b [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
            '<Benchmark><Rule id="r"><title>&x;</title><fixtext>f</fixtext></Rule></Benchmark>'
        )
        self.assertEqual(benchmark.parse_xccdf(xml)[0].title, "")
