"""Test custom compliance for YANG rules: intended data is validated and normalized like backups."""

from types import SimpleNamespace

from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Platform

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.compliance import get_custom_compliance
from nautobot_golden_config_extension_yang.tests import fixtures

INTENDED_NTP = {
    "lab-sys:ntp": {
        "enabled": True,
        # Another order and an explicit default: the same configuration once normalized.
        "server": [{"address": "192.0.2.2", "prefer": False}, {"address": "192.0.2.1", "prefer": True}],
    }
}


@fixtures.yang_platform
class CustomComplianceTest(TestCase):
    """Compliance of lab devices against their backups."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)

    def check(self, slug, intended, device=None):
        """Compliance of the device's backup against `intended`, a document keyed by rule path."""
        device = device or self.devices[1]
        actual, _ = collect_documents(device, adapter_factory=fixtures.adapter_factory())
        return get_custom_compliance(
            SimpleNamespace(rule=self.rules[slug], device=device, actual=actual, intended=intended)
        )

    def test_normalized_intended_data_matches_the_backup(self):
        result = self.check("ntp", {fixtures.NTP: INTENDED_NTP})
        self.assertTrue(result["compliance"], result)
        self.assertEqual(result["compliance_int"], 1)
        # Secrets are compared masked: a clear-text intended password matches the device's hash.
        result = self.check("aaa", {fixtures.AAA: {"lab-sys:aaa": {"user": [{"name": "admin", "password": "x"}]}}})
        self.assertTrue(result["compliance"], result)

    def test_differences_are_non_compliant(self):
        intended = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.9"}]}}
        result = self.check("ntp", {fixtures.NTP: intended})
        self.assertFalse(result["compliance"])
        self.assertEqual(result["compliance_int"], 0)
        self.assertTrue(result["missing"] or result["extra"])

    def test_invalid_intended_data_is_reported(self):
        intended = {fixtures.NTP: {"lab-sys:ntp": {"enabled": True, "servers": []}}}
        result = self.check("ntp", intended)
        self.assertFalse(result["compliance"])
        self.assertEqual(result["missing"][0], "Intended data is not valid:")
        self.assertIn(fixtures.NTP, result["missing"][1])

    def test_path_the_release_lacks_is_reported(self):
        result = self.check("system", {fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"}}, device=self.devices[0])
        self.assertFalse(result["compliance"])
        self.assertIn(f"`{fixtures.BANNER}` is not in the YANG schema of", result["missing"][1])
        self.assertIn("this release does not support it", result["missing"][1])

    def test_device_without_schema_is_reported(self):
        actual, _ = collect_documents(self.devices[0], adapter_factory=fixtures.adapter_factory())
        models.YangSchema.objects.all().delete()
        result = get_custom_compliance(
            SimpleNamespace(rule=self.rules["ntp"], device=self.devices[0], actual=actual, intended={})
        )
        self.assertFalse(result["compliance"])
        self.assertIn("has no YANG schema yet", result["missing"][0])

    def test_other_rules_use_golden_configs_comparison(self):
        rule = self.rules["ntp"]
        rule.platform = Platform.objects.create(name="CLI OS", network_driver="cisco_ios")
        result = get_custom_compliance(
            SimpleNamespace(rule=rule, device=self.devices[0], actual={"a": 1}, intended={"a": 1}, ordered=False)
        )
        self.assertTrue(result["compliance"])
