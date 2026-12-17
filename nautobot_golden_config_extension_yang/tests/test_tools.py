"""Test the control catalog's coverage, pack import, the CLI-to-path finder and the tool views."""

from pathlib import Path
from unittest import mock

import yaml
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from nautobot.apps.testing import TestCase, TransactionTestCase, run_job_for_testing
from nautobot.dcim.models import Manufacturer, Platform
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import FileProxy, Job
from nautobot.users.models import ObjectPermission
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.catalog import catalog_entries, coverage, reviewed_mappings
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.finder import find_paths, unverified_reason, words
from nautobot_golden_config_extension_yang.packs import import_control_pack
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import DEVIATIONS, TYPES, factory
from nautobot_golden_config_extension_yang.tests.test_yang_rules import CATALOG, SYSTEM

# The library's fixture; the app tests run from the repository checkout, where it is a sibling folder.
XCCDF_FIXTURE = (
    Path(__file__).resolve().parents[2] / "yang-adapters" / "tests" / "fixtures" / "xccdf" / "network_device_stig.xml"
)


class CatalogCoverageTest(TestCase):
    """The shipped SR Linux catalog: every control is classified and mapped controls have reviewed paths."""

    def test_every_sr_linux_control_is_classified(self):
        rows = {row.control: row for row in coverage("nokia_srl")}
        self.assertEqual(len(rows), 16)
        self.assertEqual(
            {control for control, row in rows.items() if row.status == "not-applicable"},
            {"telnet-disabled", "legacy-services-disabled"},
        )
        self.assertEqual(rows["ntp-servers"].status, "openconfig")
        self.assertEqual(rows["authentication-retries"].status, "native")
        self.assertNotIn("unmapped", {row.status for row in rows.values()})
        self.assertEqual(rows["http-management-disabled"].path.count("[name=mgmt]"), 1)

    def test_mapped_controls_have_reviewed_cli(self):
        reviewed = {mapping.control for mapping in reviewed_mappings("nokia_srl")}
        self.assertEqual(reviewed, {entry.control for entry in catalog_entries("nokia_srl")})
        self.assertEqual(reviewed_mappings("no_such_driver"), ())


class ControlPackTest(TestCase):
    """Importing the SR Linux pack creates one YANG rule per mapped control, once."""

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Pack Vendor")
        cls.platform = Platform.objects.create(name="SR Linux", network_driver="nokia_srl", manufacturer=manufacturer)

    def test_import_is_idempotent_and_respects_existing_rules(self):
        banner = ComplianceFeature.objects.create(name="login-banner", slug="login-banner")
        ComplianceRule.objects.create(
            feature=banner,
            platform=self.platform,
            config_type=ComplianceRuleConfigTypeChoice.TYPE_CLI,
            match_config="set / system banner",
        )
        first = import_control_pack(self.platform)
        self.assertEqual(len(first.created), 13)
        self.assertEqual(first.skipped, {"login-banner": "already has a CLI rule"})
        self.assertEqual(set(first.not_enforced), {"telnet-disabled", "legacy-services-disabled"})
        rule = ComplianceRule.objects.get(feature__slug="ntp-servers", platform=self.platform)
        self.assertEqual(rule.match_config, "/restconf/data/openconfig-system:system/ntp/servers")
        self.assertTrue(rule.custom_compliance)
        self.assertEqual(rule.yang_extension.canonical_path, "openconfig-system:system/ntp/servers")
        json_rpc = ComplianceRule.objects.get(feature__slug="http-management-disabled", platform=self.platform)
        self.assertIn("/network-instance=mgmt/http/admin-state", json_rpc.match_config)

        second = import_control_pack(self.platform)
        self.assertEqual((second.created, len(second.unchanged)), ([], 13))

    def test_overwrite_points_rules_at_the_pack_path(self):
        import_control_pack(self.platform)
        rule = ComplianceRule.objects.get(feature__slug="ntp-servers", platform=self.platform)
        rule.yang_extension.delete()
        rule.match_config = "/restconf/data/openconfig-system:system/ntp"
        rule.validated_save()
        self.assertIn("ntp-servers", import_control_pack(self.platform).skipped)
        self.assertEqual(import_control_pack(self.platform, overwrite=True).updated, ["ntp-servers"])
        rule.refresh_from_db()
        self.assertEqual(rule.match_config, "/restconf/data/openconfig-system:system/ntp/servers")


class FinderTest(TestCase):
    """CLI lines find reviewed paths without a schema; keywords search a discovered schema."""

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Finder Vendor")
        cls.srl = Platform.objects.create(name="SR Linux", network_driver="nokia_srl", manufacturer=manufacturer)
        cls.lab_platform, devices = fixtures.create_lab_devices()
        with mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG):
            SchemaDiscovery(
                adapter_factory=factory({"lab-types": TYPES, "lab-sys": SYSTEM, "lab-dev": DEVIATIONS})
            ).run(devices[0])

    def test_words_drop_verbs_and_values(self):
        self.assertEqual(
            words('set / system banner login-banner "Authorized access only."'), {"system", "banner", "login-banner"}
        )

    def test_cli_line_finds_reviewed_native_and_openconfig_paths(self):
        matches = find_paths(self.srl, "set / system ntp server 192.0.2.1")
        paths = {match.path: match for match in matches}
        # The lab showed the CLI changes the NTP container; the reviewed mapping records that path.
        self.assertIn("openconfig-system:system/ntp", paths)
        self.assertEqual(paths["openconfig-system:system/ntp"].source, "reviewed")
        self.assertTrue(any(match.family == "native" for match in matches))
        self.assertEqual(find_paths(self.srl, "set /"), [])

    def test_keywords_search_the_schema(self):
        matches = find_paths(self.lab_platform, "ntp server")
        self.assertEqual(matches[0].path, "lab-sys:system/ntp/server")
        self.assertEqual(matches[0].source, "schema")
        self.assertEqual(matches[0].status, "")  # Not a tracked path.
        tracked = find_paths(self.lab_platform, "ntp")[0]
        self.assertEqual(
            (tracked.path, tracked.status), ("lab-sys:system/ntp", choices.TrackedPathStatusChoices.ADVERTISED)
        )

    def test_unverified_reason(self):
        self.assertIn("not been probed", unverified_reason(self.lab_platform, "lab-sys:system/ntp"))
        models.TrackedPath.objects.filter(canonical_path="lab-sys:system/ntp").update(
            status=choices.TrackedPathStatusChoices.EMPTY
        )
        self.assertIn("found no data at this path (empty)", unverified_reason(self.lab_platform, "lab-sys:system/ntp"))
        # One SchemaSet per protocol tracks the path; one verified probe is enough.
        tracked = models.TrackedPath.objects.filter(canonical_path="lab-sys:system/ntp").first()
        tracked.status = choices.TrackedPathStatusChoices.VERIFIED
        tracked.validated_save()
        self.assertEqual(unverified_reason(self.lab_platform, "lab-sys:system/ntp"), "")
        self.assertIn("No verification probe", unverified_reason(self.lab_platform, "lab-sys:system/ntp/server"))


class ToolViewsTest(TestCase):
    """The finder, coverage and rule authoring pages, with permissions enforced."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, devices = fixtures.create_lab_devices()
        with mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG):
            SchemaDiscovery(
                adapter_factory=factory({"lab-types": TYPES, "lab-sys": SYSTEM, "lab-dev": DEVIATIONS})
            ).run(devices[0])
        cls.feature = ComplianceFeature.objects.create(name="ntp", slug="ntp")

    def test_pages_need_permissions(self):
        for name in ("cli_path_finder", "control_coverage", "yang_rule_create", "path_search"):
            with self.subTest(name=name):
                response = self.client.get(reverse(f"plugins:nautobot_golden_config_extension_yang:{name}"))
                self.assertEqual(response.status_code, 403)

    def test_finder_and_suggestions(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_trackedpath", "dcim.view_platform")
        url = reverse("plugins:nautobot_golden_config_extension_yang:cli_path_finder")
        response = self.client.get(url, {"platform": self.platform.pk, "q": "ntp server"})
        self.assertContains(response, "lab-sys:system/ntp/server")
        suggestions = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:path_search"),
            {"platform": self.platform.pk, "q": "ntp server"},
        ).json()["results"]
        self.assertEqual(suggestions[0]["path"], "lab-sys:system/ntp/server")
        self.assertEqual(suggestions[0]["status"], "untracked")

    def test_coverage_page(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.view_yangruleextension",
            "nautobot_golden_config.view_compliancerule",
            "dcim.view_platform",
        )
        Platform.objects.create(name="SR Linux", network_driver="nokia_srl", manufacturer=self.platform.manufacturer)
        response = self.client.get(reverse("plugins:nautobot_golden_config_extension_yang:control_coverage"))
        self.assertContains(response, "NTP servers configured")
        self.assertContains(response, "SR Linux has no Telnet server.")

    def test_create_rule_checks_schema_and_verification(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_yangruleextension",
            "nautobot_golden_config.add_compliancerule",
            "nautobot_golden_config_extension_yang.view_yangruleextension",
            "nautobot_golden_config.view_compliancefeature",
            "dcim.view_platform",
        )
        url = reverse("plugins:nautobot_golden_config_extension_yang:yang_rule_create")
        data = {"platform": self.platform.pk, "feature": self.feature.pk, "path": "lab-sys:system/nope"}
        self.assertContains(self.client.post(url, data), "is not in the schema sets")
        data["path"] = "lab-sys:system/ntp"
        self.assertContains(self.client.post(url, data), "This path is not verified")
        data["allow_unverified"] = "on"
        response = self.client.post(url, data)
        rule = ComplianceRule.objects.get(feature=self.feature, platform=self.platform)
        self.assertRedirects(response, rule.yang_extension.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(rule.config_type, ComplianceRuleConfigTypeChoice.TYPE_YANG)
        self.assertEqual(rule.match_config, "/restconf/data/lab-sys:system/ntp")
        self.assertTrue(rule.custom_compliance)
        # Golden Config allows one rule per feature and platform.
        self.assertContains(self.client.post(url, data), "already has a rule")

    def _rule_form(self, **data):
        url = reverse("plugins:nautobot_golden_config_extension_yang:yang_rule_create")
        return self.client.post(
            url, {"platform": self.platform.pk, "path": "lab-sys:system/ntp", "allow_unverified": "on", **data}
        )

    def test_new_feature_needs_a_free_slug_and_permission(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_yangruleextension",
            "nautobot_golden_config.add_compliancerule",
            "dcim.view_platform",
        )
        # `NTP` is a new name, but its slug is the existing feature's.
        self.assertContains(self._rule_form(new_feature="NTP"), "exists; choose it above")
        self.assertContains(self._rule_form(new_feature="Time"), "permission to create Golden Config features")
        self.assertFalse(ComplianceFeature.objects.filter(name="Time").exists())

    def test_rule_outside_object_permissions_is_rolled_back(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_yangruleextension",
            "nautobot_golden_config.view_compliancefeature",
            "dcim.view_platform",
        )
        permission = ObjectPermission.objects.create(
            name="Other platform rules", actions=["add"], constraints={"platform__name": "Not this one"}
        )
        permission.object_types.add(ContentType.objects.get_for_model(ComplianceRule))
        permission.users.add(self.user)
        response = self._rule_form(feature=self.feature.pk)
        self.assertContains(response, "You do not have permission to create")
        self.assertFalse(ComplianceRule.objects.filter(feature=self.feature, platform=self.platform).exists())

    def test_malformed_platform_returns_no_suggestions(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_trackedpath")
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:path_search"), {"platform": "nope", "q": "ntp"}
        )
        self.assertEqual(response.json(), {"results": []})


class ImportBenchmarkJobTest(TransactionTestCase):
    """The STIG importer attaches a draft catalog in the lab mapping format."""

    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_superuser(username="benchmark-user")
        self.job = Job.objects.get(job_class_name="ImportBenchmark")
        self.job.enabled = True
        self.job.save()

    def run_with(self, content: bytes):
        """Run the job on an uploaded file with `content`."""
        upload = FileProxy.objects.create(
            name="stig-xccdf.xml", file=SimpleUploadedFile(name="stig-xccdf.xml", content=content)
        )
        return run_job_for_testing(self.job, username=self.user.username, job_kwargs={"benchmark": upload.pk})

    def test_draft_catalog_from_fixture(self):
        result = self.run_with(XCCDF_FIXTURE.read_bytes())
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        draft = yaml.safe_load(result.files.get(name="draft_controls.yml").file.read())
        self.assertEqual([control["id"] for control in draft["controls"]], ["test-nd-000010"])
        self.assertEqual(draft["controls"][0]["cli"], [])
        self.assertIn("lockout-policy attempts 3", draft["controls"][0]["remediation"])
        self.assertEqual(
            {(rule["id"], rule["classification"]) for rule in draft["not_automatable"]},
            {("test-nd-000020", "state"), ("test-nd-000030", "manual")},
        )

    def test_unreadable_file_fails(self):
        result = self.run_with(b"<config/>")
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertTrue(result.job_log_entries.filter(message__contains="not a readable XCCDF benchmark").exists())
