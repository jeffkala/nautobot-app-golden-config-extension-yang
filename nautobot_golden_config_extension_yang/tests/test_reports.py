"""Test the upgrade impact report: control changes, module differences, affected rules and pre-flight."""

import json
from unittest import mock

from django.core.cache import cache
from nautobot.apps.testing import TestCase
from nautobot_golden_config.models import GoldenConfig

from nautobot_golden_config_extension_yang import compiled, models, reports
from nautobot_golden_config_extension_yang.tests import fixtures


@mock.patch("nautobot_golden_config_extension_yang.reports.catalog_entries", return_value=fixtures.CATALOG_ENTRIES)
class UpgradeImpactTest(TestCase):
    """Release 1.0 runs on `lab0`; 2.0, which adds `login-banner`, runs on `lab1` and `lab2`."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()
        cls.old_schema = models.YangSchema.objects.get(software_version=cls.devices[0].software_version)
        cls.new_schema = models.YangSchema.objects.get(software_version=cls.devices[1].software_version)

    def setUp(self):
        super().setUp()
        cache.clear()
        compiled.clear()
        self.addCleanup(compiled.clear)

    def view_all(self):
        """Let the test user view the devices, rules and intended data the report reads."""
        self.add_permissions(
            "dcim.view_device", "nautobot_golden_config.view_compliancerule", "nautobot_golden_config.view_goldenconfig"
        )

    def test_lists_control_changes_affected_rules_and_preflight(self, _entries):
        self.view_all()
        GoldenConfig.objects.create(
            device=self.devices[0], intended_config=json.dumps({fixtures.NTP: {"lab-sys:ntp": {"servers": []}}})
        )
        impact = reports.upgrade_impact(self.old_schema, self.new_schema, self.user)
        self.assertEqual(
            {control.entry.path: control.status for control in impact.controls},
            {
                fixtures.HOSTNAME: "unchanged",
                fixtures.BANNER: "added",
                fixtures.NTP: "unchanged",
                # The deviation removes key-id in both releases.
                "lab-sys:system/ntp/server/key-id": "unsupported",
            },
        )
        self.assertEqual(impact.affected_rules, [self.rules["system"]])
        (result,) = impact.preflight
        self.assertEqual(result.device, self.devices[0])
        self.assertIn(f"`{fixtures.NTP}`", result.errors[0])
        self.assertEqual(impact.failing_devices, [result])
        self.assertFalse(impact.preflight_capped)

    def test_malformed_rule_path_does_not_break_the_report(self, _entries):
        self.view_all()
        # Created without validation, as a rule saved before the validator existed would be.
        broken = fixtures.lab_rule(self.platform, "broken", "lab-sys:system/ntp[")
        impact = reports.upgrade_impact(self.old_schema, self.new_schema, self.user)
        self.assertNotIn(broken, impact.affected_rules)
        self.assertIn(self.rules["system"], impact.affected_rules)

    def test_only_what_the_user_may_view_is_reported(self, _entries):
        self.add_permissions("dcim.view_device", constraints={"name": "lab1"})
        GoldenConfig.objects.create(device=self.devices[1], intended_config="{}")
        impact = reports.upgrade_impact(self.new_schema, self.old_schema, self.user)
        self.assertEqual([result.device for result in impact.preflight], [self.devices[1]])
        self.assertEqual(impact.device_count, 1)
        # Without permission to view rules or intended data, neither is reported.
        self.assertEqual(impact.affected_rules, [])
        self.assertTrue(impact.preflight[0].no_intended)

    def test_preflight_checks_at_most_the_cap_and_counts_the_rest(self, _entries):
        self.view_all()
        with mock.patch.object(reports, "MAX_PREFLIGHT_DEVICES", 1):
            impact = reports.upgrade_impact(self.new_schema, self.old_schema, self.user)
        self.assertEqual([result.device for result in impact.preflight], [self.devices[1]])
        self.assertEqual(impact.device_count, 2)
        self.assertTrue(impact.preflight_capped)

    def test_preflight_result_per_intended_configuration(self, _entries):
        self.view_all()
        device = self.devices[0]
        cases = (
            ("no intended configuration", None, True, []),
            ("not JSON", "hostname lab0", False, ["The intended configuration is not JSON."]),
            ("valid", json.dumps({fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"}}), False, []),
        )
        for name, text, no_intended, errors in cases:
            with self.subTest(name):
                GoldenConfig.objects.filter(device=device).delete()
                if text is not None:
                    GoldenConfig.objects.create(device=device, intended_config=text)
                result = reports.preflight([device], self.new_schema, self.user)[0]
                self.assertEqual((result.no_intended, result.errors), (no_intended, errors))
        with self.subTest("invalid"):
            GoldenConfig.objects.filter(device=device).update(
                intended_config=json.dumps({fixtures.HOSTNAME: {"lab-sys:hostname": "x" * 65}})
            )
            result = reports.preflight([device], self.new_schema, self.user)[0]
            self.assertEqual(len(result.errors), 1)
            self.assertIn(f"`{fixtures.HOSTNAME}`", result.errors[0])


class ModuleDifferencesTest(TestCase):
    """Module differences compare the inventories of two schemas without compiling them."""

    def test_new_deviations_and_same_revision_conflicts(self):
        source = models.YangSchema(
            modules=[
                {"name": "sys", "revision": "1", "sha256": "a", "deviations": ["sys-dev"]},
                {"name": "ntp", "revision": "2", "sha256": "b"},
                {"name": "aaa", "revision": "3", "sha256": "c"},
            ]
        )
        target = models.YangSchema(
            modules=[
                {"name": "sys", "revision": "1", "sha256": "a", "deviations": ["sys-dev", "sys-dev2"]},
                {"name": "ntp", "revision": "2", "sha256": "changed"},
                {"name": "aaa", "revision": "4", "sha256": "other"},
                {"name": "new", "revision": "1", "sha256": "d", "deviations": ["new-dev"]},
            ]
        )
        new_deviations, conflicting = reports.module_differences(source, target)
        self.assertEqual(new_deviations, {"sys": ["sys-dev2"]})
        self.assertEqual(conflicting, [("ntp", "2")])
