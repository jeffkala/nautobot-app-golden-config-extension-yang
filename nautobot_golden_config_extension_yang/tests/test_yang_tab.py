"""Test the Software Version YANG tab and the Upgrade Impact page."""

from unittest import mock

from django.core.cache import cache
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import SoftwareVersion

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.tests import fixtures

APP = "plugins:nautobot_golden_config_extension_yang"


@mock.patch("nautobot_golden_config_extension_yang.reports.catalog_entries", return_value=fixtures.CATALOG_ENTRIES)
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

    def test_rule_path_status_is_a_badge(self, _entries):
        self.assertBodyContains(
            self.tab(), '<span class="badge bg-danger" title="The software version does not have this path">'
        )

    def test_tab_says_when_the_user_may_not_view_schemas(self, _entries):
        self.remove_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        response = self.tab()
        self.assertBodyContains(response, "You do not have permission to view YANG schemas.")
        self.assertNotIn("This version has no YANG schema yet.", response.content.decode())

    def test_upgrade_impact_page_renders_the_report(self, _entries):
        self.add_permissions("dcim.view_device", "nautobot_golden_config.view_compliancerule")
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        response = self.client.get(url, {"tab": "upgrade_impact", "target": self.new_schema.pk})
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, '<span class="badge bg-info">Added</span>')
        self.assertBodyContains(response, self.rules["system"].get_absolute_url())
        self.assertBodyContains(response, "No intended data")

    def test_upgrade_impact_says_when_preflight_is_capped(self, _entries):
        self.add_permissions("dcim.view_device")
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.new_schema.pk})
        with mock.patch("nautobot_golden_config_extension_yang.reports.MAX_PREFLIGHT_DEVICES", 1):
            response = self.client.get(url, {"tab": "upgrade_impact", "target": self.old_schema.pk})
        self.assertBodyContains(response, "the first 1 of 2 devices, by name,")

    def test_upgrade_impact_with_malformed_target_is_not_found(self, _entries):
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        self.assertHttpStatus(self.client.get(url, {"tab": "upgrade_impact", "target": "nope"}), 404)
