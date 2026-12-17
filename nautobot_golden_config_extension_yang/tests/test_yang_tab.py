"""Test the Software Version YANG tab and the upgrade impact report with pre-flight."""

import json
from unittest import mock

from django.core.cache import cache
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import SoftwareVersion
from nautobot_golden_config.models import GoldenConfig

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.catalog import CatalogEntry
from nautobot_golden_config_extension_yang.tests import fixtures

APP = "plugins:nautobot_golden_config_extension_yang"
ENTRIES = [
    CatalogEntry(f"lab-{index}", path.rsplit("/", 1)[-1], path)
    for index, path in enumerate((fixtures.HOSTNAME, fixtures.BANNER, fixtures.NTP, "lab-sys:system/ntp/server/key-id"))
]


@mock.patch("nautobot_golden_config_extension_yang.reports.catalog_entries", return_value=ENTRIES)
class YangTabTest(TestCase):
    """Release 1.0 discovered from `lab0`; 2.0, which adds `login-banner`, from `lab1`."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()
        cls.old_version, cls.new_version = cls.devices[0].software_version, cls.devices[1].software_version
        cls.old_schema = models.YangSchema.objects.get(software_version=cls.old_version)
        cls.new_schema = models.YangSchema.objects.get(software_version=cls.new_version)

    def setUp(self):
        super().setUp()
        cache.clear()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.add_permissions("dcim.view_softwareversion", "nautobot_golden_config_extension_yang.view_yangschema")

    def tab(self, version=None, **params):
        """GET the YANG tab of a software version, 1.0 by default."""
        url = reverse(f"{APP}:softwareversion_yang", kwargs={"pk": (version or self.old_version).pk})
        return self.client.get(url, {"tab": "yang", **params})

    def test_tab_lists_the_schema_rule_paths_and_path_tree(self, _entries):
        response = self.tab()
        self.assertHttpStatus(response, 200)
        content = response.content.decode()
        self.assertIn(f"<code>{fixtures.BANNER}</code>", content)
        self.assertIn("Not in schema", content)
        self.assertIn("<code>lab-sys:system</code>", content)
        self.assertIn("<code>hostname</code>", content)

    def test_tab_is_linked_from_the_software_version(self, _entries):
        response = self.client.get(self.old_version.get_absolute_url())
        self.assertBodyContains(response, reverse(f"{APP}:softwareversion_yang", kwargs={"pk": self.old_version.pk}))

    def test_version_without_schema_says_to_run_discovery(self, _entries):
        version = SoftwareVersion.objects.create(platform=self.platform, version="3.0", status=self.old_version.status)
        self.assertBodyContains(self.tab(version), "This version has no YANG schema yet.")

    def test_path_search(self, _entries):
        content = self.tab(path="hostname").content.decode()
        self.assertIn("1 path contain", content)
        self.assertIn(fixtures.HOSTNAME, content)

    def test_upgrade_impact_lists_changes_rules_and_preflight(self, _entries):
        GoldenConfig.objects.create(
            device=self.devices[0],
            intended_config=json.dumps({fixtures.NTP: {"lab-sys:ntp": {"servers": []}}}),
        )
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        response = self.client.get(url, {"tab": "upgrade_impact", "target": self.new_schema.pk})
        self.assertHttpStatus(response, 200)
        impact = response.context["impact"]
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

    def test_upgrade_impact_with_malformed_target_is_not_found(self, _entries):
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        self.assertHttpStatus(self.client.get(url, {"tab": "upgrade_impact", "target": "nope"}), 404)
