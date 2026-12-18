"""Test the custom validator that checks YANG rule paths on Golden Config's compliance rule form and API."""

from django.core.cache import cache
from django.core.exceptions import ValidationError
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Platform
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.tests import fixtures


@fixtures.yang_platform
class ComplianceRuleYangPathTest(TestCase):
    """JSON rules on YANG platforms need custom compliance and paths every discovered release has."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, devices = fixtures.create_lab_devices()
        fixtures.lab_rule(cls.platform, "system", fixtures.HOSTNAME)
        fixtures.discover(devices[0])
        cls.feature = ComplianceFeature.objects.create(name="new", slug="new")

    def setUp(self):
        super().setUp()
        cache.clear()

    def rule(self, match_config, **kwargs):
        """An unsaved JSON rule on the lab platform."""
        kwargs.setdefault("platform", self.platform)
        kwargs.setdefault("custom_compliance", True)
        return ComplianceRule(
            feature=self.feature,
            config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON,
            match_config=match_config,
            **kwargs,
        )

    def errors(self, rule):
        """The validation errors of `rule` by field; empty when it saves."""
        try:
            rule.validated_save()
        except ValidationError as error:
            return error.message_dict
        return {}

    def test_paths_in_the_schema_are_accepted(self):
        self.assertEqual(self.errors(self.rule(f"{fixtures.NTP}\nlab-sys:system/ntp/server[address=192.0.2.1]")), {})

    def test_path_errors_are_readable(self):
        cases = (
            (
                "lab-sys:system/ntpp",
                "is not a config path in the YANG schema of Lab OS - 1.0. Closest paths: `lab-sys:system/ntp`",
            ),
            ("lab-sys:system/ntp/server/prefer", "List `server` in `lab-sys:system/ntp/server/prefer` needs keys"),
            ("not a path", ""),
        )
        for path, message in cases:
            with self.subTest(path=path):
                errors = self.errors(self.rule(path))
                self.assertIn("match_config", errors)
                self.assertIn(message, " ".join(errors["match_config"]))

    def test_yang_rules_need_custom_compliance_and_a_path(self):
        self.assertIn("custom_compliance", self.errors(self.rule(fixtures.NTP, custom_compliance=False)))
        self.assertIn("match_config", self.errors(self.rule("")))

    def test_every_error_is_reported_at_once(self):
        errors = self.errors(self.rule("lab-sys:system/ntpp\nlab-sys:system/ntp[", custom_compliance=False))
        self.assertIn("custom_compliance", errors)
        self.assertEqual(len(errors["match_config"]), 2, errors)

    def test_malformed_path_is_rejected_without_a_schema(self):
        models.YangSchema.objects.all().delete()
        self.assertIn("match_config", self.errors(self.rule("lab-sys:system/ntp[")))

    def test_platforms_without_a_schema_or_yang_are_not_checked(self):
        models.YangSchema.objects.all().delete()
        self.assertEqual(self.errors(self.rule("lab-sys:anything")), {})
        other = Platform.objects.create(name="CLI OS", network_driver="cisco_ios")
        self.assertEqual(self.errors(self.rule("anything", platform=other, custom_compliance=False)), {})
