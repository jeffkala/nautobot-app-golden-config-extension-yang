"""Test the Software Version YANG tab, bulk adoption and the upgrade impact report."""

from unittest import mock

from django.core.cache import cache
from django.urls import reverse
from nautobot.apps.testing import TestCase

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.catalog import CatalogEntry
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import (
    CATALOG,
    DEVIATIONS,
    SYSTEM_V1,
    SYSTEM_V2,
    TYPES,
    factory,
)

ENTRIES = [CatalogEntry(f"lab-{index}", path.rsplit("/", 1)[-1], path, "exact") for index, path in enumerate(CATALOG)]


@mock.patch("nautobot_golden_config_extension_yang.reports.catalog_entries", return_value=ENTRIES)
class YangTabTest(TestCase):
    """Two releases discovered: 1.0 with lab-sys v1, 2.0 with lab-sys v2 (adds login-banner)."""

    @classmethod
    def setUpTestData(cls):
        _, devices = fixtures.create_lab_devices()
        cls.old_version, cls.new_version = devices[0].software_version, devices[1].software_version
        with mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG):
            for device, system in ((devices[0], SYSTEM_V1), (devices[1], SYSTEM_V2)):
                sources = {"lab-types": TYPES, "lab-sys": system, "lab-dev": DEVIATIONS}
                SchemaDiscovery(adapter_factory=factory(sources)).run(device)
                # Adopted before 2.0 is discovered, so the changed lab-sys needs review there; then reset.
                models.ModuleAdoption.objects.filter(module__name="lab-sys", status="discovered").update(
                    status="adopted"
                )
        models.ModuleAdoption.objects.filter(status="adopted").update(status="discovered")
        cls.old_set = models.SchemaBinding.objects.get(software_version=cls.old_version, protocol="netconf").schema_set
        cls.new_set = models.SchemaBinding.objects.get(software_version=cls.new_version, protocol="netconf").schema_set

    def setUp(self):
        super().setUp()
        cache.clear()
        self.add_permissions(
            "dcim.view_softwareversion",
            "nautobot_golden_config_extension_yang.view_schemabinding",
            "nautobot_golden_config_extension_yang.view_schemaset",
            "nautobot_golden_config_extension_yang.view_moduleadoption",
            "nautobot_golden_config_extension_yang.view_yangmodule",
        )

    def tab(self, **params):
        """GET the YANG tab of the 1.0 version, showing its NETCONF set."""
        url = reverse(
            "plugins:nautobot_golden_config_extension_yang:softwareversion_yang", kwargs={"pk": self.old_version.pk}
        )
        return self.client.get(url, {"tab": "yang", "schema_set": self.old_set.pk, **params})

    def set_status(self, status, *modules, return_url="/dcim/software-versions/"):
        """POST a bulk status change for `modules` of the 1.0 NETCONF set."""
        pks = self.old_set.adoptions.filter(module__name__in=modules).values_list("pk", flat=True)
        return self.client.post(
            reverse("plugins:nautobot_golden_config_extension_yang:moduleadoption_set_status"),
            {"status": status, "pk": [str(pk) for pk in pks], "return_url": return_url},
        )

    def test_tab_lists_bindings_and_modules(self, _entries):
        response = self.tab()
        self.assertHttpStatus(response, 200)
        content = response.content.decode()
        self.assertIn(str(self.old_set), content)
        self.assertIn("lab-sys", content)
        self.assertIn("Adopt modules to browse their paths", content)

    def test_tab_offers_selection_only_to_users_who_can_change_adoptions(self, _entries):
        for can_change in (False, True):
            with self.subTest(can_change=can_change):
                if can_change:
                    self.add_permissions("nautobot_golden_config_extension_yang.change_moduleadoption")
                content = self.tab().content.decode()
                self.assertEqual('name="pk"' in content, can_change)
                self.assertEqual('name="status" value="adopted"' in content, can_change)
                self.assertEqual('name="status" value="ignored"' in content, can_change)

    def test_tab_is_linked_from_the_software_version(self, _entries):
        response = self.client.get(self.old_version.get_absolute_url())
        self.assertIn(
            reverse(
                "plugins:nautobot_golden_config_extension_yang:softwareversion_yang", kwargs={"pk": self.old_version.pk}
            ),
            response.content.decode(),
        )

    def test_bulk_adopt_records_user_and_shows_path_tree(self, _entries):
        self.add_permissions("nautobot_golden_config_extension_yang.change_moduleadoption")
        response = self.set_status(choices.AdoptionStatusChoices.ADOPTED, "lab-sys", "lab-dev")
        self.assertRedirects(response, "/dcim/software-versions/", fetch_redirect_response=False)
        adoption = self.old_set.adoptions.get(module__name="lab-sys")
        self.assertEqual(adoption.status, choices.AdoptionStatusChoices.ADOPTED)
        self.assertEqual(adoption.adopted_by, self.user)
        content = self.tab().content.decode()
        self.assertIn("<code>lab-sys:system</code>", content)
        self.assertIn("<code>hostname</code>", content)

    def test_bulk_status_needs_change_permission(self, _entries):
        self.assertHttpStatus(self.set_status(choices.AdoptionStatusChoices.IGNORED, "lab-sys"), 403)
        self.assertEqual(self.old_set.adoptions.get(module__name="lab-sys").status, "discovered")

    def test_bulk_status_ignores_offsite_return_url(self, _entries):
        self.add_permissions("nautobot_golden_config_extension_yang.change_moduleadoption")
        response = self.set_status(choices.AdoptionStatusChoices.IGNORED, "lab-sys", return_url="https://example.com/")
        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_path_search(self, _entries):
        content = self.tab(path="hostname").content.decode()
        self.assertIn("1 path contain", content)
        self.assertIn("lab-sys:system/hostname", content)

    def test_upgrade_impact_lists_catalog_changes(self, _entries):
        url = reverse(
            "plugins:nautobot_golden_config_extension_yang:schemaset_upgrade_impact", kwargs={"pk": self.old_set.pk}
        )
        response = self.client.get(url, {"tab": "upgrade_impact", "target": self.new_set.pk})
        self.assertHttpStatus(response, 200)
        impact = response.context["impact"]
        statuses = {control.entry.path: control.status for control in impact.controls}
        self.assertEqual(
            statuses,
            {
                "lab-sys:system/hostname": "unchanged",
                "lab-sys:system/login-banner": "added",
                "lab-sys:system/ntp/server": "unchanged",
                # The deviation removes key-id in both releases.
                "lab-sys:system/ntp/server/key-id": "unsupported",
            },
        )
        self.assertEqual(impact.devices_on_source, 1)
        self.assertEqual([adoption.module.name for adoption in impact.needs_review], ["lab-sys"])

    def test_upgrade_impact_with_malformed_target_is_not_found(self, _entries):
        url = reverse(
            "plugins:nautobot_golden_config_extension_yang:schemaset_upgrade_impact", kwargs={"pk": self.old_set.pk}
        )
        self.assertHttpStatus(self.client.get(url, {"tab": "upgrade_impact", "target": "nope"}), 404)
