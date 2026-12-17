"""Test which rules are YANG rules, and the schema and protocol a device uses for them."""

from nautobot.apps.testing import TestCase
from nautobot.extras.models import ConfigContext
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice

from nautobot_golden_config_extension_yang import choices, models, rules
from nautobot_golden_config_extension_yang.tests import fixtures


@fixtures.yang_platform
class YangRulesTest(TestCase):
    """A platform is a YANG platform when Golden Config's `custom_dispatcher` maps it to the app's dispatcher."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices = fixtures.create_lab_devices()
        cls.rule = fixtures.lab_rule(cls.platform, "system", fixtures.HOSTNAME, "", f"  {fixtures.NTP}  ")
        cls.yang_schema = models.YangSchema.objects.create(
            software_version=cls.devices[0].software_version, protocol=choices.ProtocolChoices.NETCONF, fingerprint="0"
        )

    def test_yang_rules_are_json_rules_on_yang_platforms(self):
        self.assertTrue(rules.is_yang_driver(fixtures.LAB_DRIVER))
        self.assertTrue(rules.is_yang_driver("nokia_srl"))
        self.assertFalse(rules.is_yang_driver("cisco_ios"))
        self.assertTrue(rules.is_yang_rule(self.rule))
        self.rule.config_type = ComplianceRuleConfigTypeChoice.TYPE_CLI
        self.assertFalse(rules.is_yang_rule(self.rule))
        self.platform.network_driver = "cisco_ios"
        self.assertFalse(rules.is_yang_platform(self.platform))
        self.assertFalse(rules.is_yang_platform(None))

    def test_rule_paths_are_the_lines_of_match_config(self):
        self.assertEqual(rules.rule_paths(self.rule), [fixtures.HOSTNAME, fixtures.NTP])
        fixtures.lab_rule(self.platform, "ntp", fixtures.NTP)
        self.assertEqual(rules.platform_paths(self.platform), sorted([fixtures.HOSTNAME, fixtures.NTP]))

    def test_device_type_schema_wins_over_the_general_one(self):
        device = self.devices[0]
        self.assertEqual(rules.device_schema(device), self.yang_schema)
        specific = models.YangSchema.objects.create(
            software_version=device.software_version,
            device_type=device.device_type,
            protocol=choices.ProtocolChoices.GNMI,
            fingerprint="1",
        )
        self.assertEqual(rules.device_schema(device), specific)
        with self.assertRaisesRegex(rules.YangSetupError, "2.0 has no YANG schema yet. Run the Discover YANG Schemas"):
            rules.device_schema(self.devices[1])

    def test_config_context_overrides_the_protocol(self):
        device = self.devices[0]
        self.assertEqual(rules.device_protocol(device, self.yang_schema), choices.ProtocolChoices.NETCONF)
        context = ConfigContext.objects.create(name="YANG protocol", data={rules.APP_CONTEXT_KEY: {"protocol": "gnmi"}})
        self.assertEqual(rules.device_protocol(device, self.yang_schema), choices.ProtocolChoices.GNMI)
        context.data = {rules.APP_CONTEXT_KEY: {"protocol": "telnet"}}
        context.save()
        with self.assertRaisesRegex(rules.YangSetupError, "sets YANG protocol `telnet`"):
            rules.device_protocol(device, self.yang_schema)
