"""Test the Software Version YANG tab and the Upgrade Impact page."""

from unittest import mock

from django.core.cache import cache
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import SoftwareVersion

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.tests import fixtures

APP = "plugins:nautobot_golden_config_extension_yang"
TAB_PERMISSIONS = (
    "dcim.view_softwareversion",
    "nautobot_golden_config_extension_yang.view_yangschema",
    "nautobot_golden_config_extension_yang.view_yangpath",
)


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
        self.add_permissions(*TAB_PERMISSIONS)

    def tab(self, version=None, **params):
        """GET the YANG tab of a software version, 1.0 by default."""
        url = reverse(f"{APP}:softwareversion_yang", kwargs={"pk": (version or self.old_version).pk})
        return self.client.get(url, {"tab": "yang", **params})

    def test_tab_lists_the_rule_paths_and_config_paths(self):
        response = self.tab()
        self.assertHttpStatus(response, 200)
        content = response.content.decode()
        self.assertIn(f"<code>{fixtures.BANNER}</code>", content)
        self.assertIn("Not in release", content)
        self.assertIn(f"<code>{fixtures.HOSTNAME}</code>", content)
        self.assertIn("name (string)", content)
        self.assertIn(f"yang_schema={self.old_schema.pk}", content)

    def test_tab_is_linked_from_the_software_version(self):
        response = self.client.get(self.old_version.get_absolute_url())
        self.assertBodyContains(response, reverse(f"{APP}:softwareversion_yang", kwargs={"pk": self.old_version.pk}))

    def test_version_without_schema_says_to_run_discovery(self):
        version = SoftwareVersion.objects.create(platform=self.platform, version="3.0", status=self.old_version.status)
        self.assertBodyContains(
            self.tab(version), "This version has no YANG schema yet. Use the <em>Discover YANG Schema</em>"
        )

    def test_path_search_matches_paths_and_descriptions(self):
        response = self.tab(path="hostname")
        self.assertEqual([row.path for row in response.context["path_table"].data], [fixtures.HOSTNAME])
        self.assertBodyContains(response, "that contain <code>hostname</code>")
        self.assertIn("lab-sys:system/ntp/server/prefer", self.tab(path="reachable").content.decode())

    def test_config_paths_are_paged_with_the_tab_kept(self):
        response = self.tab(per_page=2, page=2, schema=self.old_schema.pk)
        self.assertEqual(response.context["path_table"].page.number, 2)
        self.assertEqual(len(response.context["path_table"].page.object_list), 2)
        self.assertRegex(
            response.content.decode(), r'href="\?[^"]*tab=yang[^"]*page=1|href="\?[^"]*page=1[^"]*tab=yang'
        )

    def test_rule_path_status_is_a_badge(self):
        self.assertBodyContains(
            self.tab(),
            '<span class="badge bg-danger" title="This software version\'s YANG schema has no such config path.">',
        )

    def test_tab_says_when_the_user_may_not_view_schemas(self):
        self.remove_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        response = self.tab()
        self.assertBodyContains(response, "You do not have permission to view YANG schemas.")
        self.assertNotIn("This version has no YANG schema yet.", response.content.decode())

    def test_upgrade_impact_page_renders_the_report(self):
        self.add_permissions("dcim.view_device", "nautobot_golden_config.view_compliancerule")
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        response = self.client.get(url, {"tab": "upgrade_impact", "target": self.new_schema.pk})
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, "Only the target version has this path.")
        self.assertBodyContains(response, self.rules["system"].get_absolute_url())
        self.assertBodyContains(response, "No intended data")

    def test_upgrade_impact_says_when_preflight_is_capped(self):
        self.add_permissions("dcim.view_device")
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.new_schema.pk})
        with mock.patch("nautobot_golden_config_extension_yang.reports.MAX_PREFLIGHT_DEVICES", 1):
            response = self.client.get(url, {"tab": "upgrade_impact", "target": self.old_schema.pk})
        self.assertBodyContains(response, "the first 1 of 2 devices, by name,")

    def test_upgrade_impact_with_malformed_target_is_not_found(self):
        url = reverse(f"{APP}:yangschema_upgrade_impact", kwargs={"pk": self.old_schema.pk})
        self.assertHttpStatus(self.client.get(url, {"tab": "upgrade_impact", "target": "nope"}), 404)
