"""Test the CLI-to-Path Finder: matching, ranking, and building a Golden Config rule from CLI lines (ADR-0049)."""

from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Manufacturer, Platform
from nautobot_golden_config.models import ComplianceFeature

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.finder import PathFinder, find_paths, words
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tool_views import rule_form_url

APP = "nautobot_golden_config_extension_yang"
FINDER_URL = f"plugins:{APP}:cli_path_finder"
PREFER = "lab-sys:system/ntp/server/prefer"
MOTD = "lab-extra:extra/motd"


class FinderTest(TestCase):
    """CLI lines find reviewed paths without a schema, and the config paths of the discovered schemas."""

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Finder Vendor")
        cls.srl = Platform.objects.create(name="SR Linux", network_driver="nokia_srl", manufacturer=manufacturer)
        cls.platform, devices = fixtures.create_lab_devices()
        fixtures.lab_rule(cls.platform, "ntp", fixtures.NTP)
        fixtures.discover(devices[0], fixtures.lab_sources(**{"lab-extra": fixtures.EXTRA}))

    def find(self, platform, text):
        """Find paths as a user who may view YANG schemas and their paths."""
        self.add_permissions(f"{APP}.view_yangschema", f"{APP}.view_yangpath")
        return find_paths(platform, text, self.user)

    def test_words_drop_verbs_and_values_and_split_hyphens_and_plurals(self):
        self.assertEqual(
            words('set / system banner login-banner "Authorized access only." servers address'),
            {"system", "banner", "login", "server", "address"},
        )

    def test_cli_line_finds_reviewed_native_and_openconfig_paths(self):
        matches = {match.path: match for match in self.find(self.srl, "set / system ntp server 192.0.2.1")}
        self.assertEqual(matches["openconfig-system:system/ntp"].source, "reviewed")
        self.assertIn("native", {match.family for match in matches.values()})
        self.assertEqual(self.find(self.srl, "set /"), [])

    def test_keywords_search_the_config_paths_with_discovery_status(self):
        first = self.find(self.platform, "ntp servers")[0]
        self.assertEqual((first.path, first.source, first.status), ("lab-sys:system/ntp/server", "schema", ""))
        ntp = self.find(self.platform, "ntp")[0]
        self.assertEqual((ntp.path, ntp.status), (fixtures.NTP, choices.PathStatusChoices.VERIFIED))

    def test_words_only_in_the_description_find_the_path(self):
        (match,) = self.find(self.platform, "server first reachable")
        self.assertEqual(match.path, PREFER)
        self.assertEqual(match.description, "Use this server first when several are reachable.")

    def test_synonyms_from_the_catalog_match(self):
        with mock.patch("nautobot_golden_config_extension_yang.finder.synonyms", return_value={"motto": ("motd",)}):
            self.assertEqual(self.find(self.platform, "extra motto")[0].path, MOTD)

    def test_paths_in_modules_the_rules_use_rank_first(self):
        # lab-sys:system and lab-extra:extra match equally well; only the ntp rule's module tells them apart.
        matches = self.find(self.platform, "extra system")
        flags = [match.used_module for match in matches]
        self.assertEqual(flags, sorted(flags, reverse=True))
        self.assertEqual(matches[0].path, "lab-sys:system")
        self.assertIn(("lab-extra:extra", False), [(match.path, match.used_module) for match in matches])

    def test_schema_search_uses_only_schemas_the_user_may_view(self):
        matches = find_paths(self.platform, "ntp server", self.user)
        self.assertEqual([match for match in matches if match.source == "schema"], [])

    def test_status_per_software_version(self):
        self.add_permissions(f"{APP}.view_yangschema", f"{APP}.view_yangpath")
        finder = PathFinder(self.platform, self.user)
        (yang_schema,) = finder.schemas
        statuses = finder.version_statuses([fixtures.NTP, PREFER, "lab-sys:system/nope"])
        self.assertEqual(statuses[fixtures.NTP], [(yang_schema, choices.PathStatusChoices.VERIFIED)])
        self.assertEqual(statuses[PREFER], [(yang_schema, "")])
        self.assertEqual(statuses["lab-sys:system/nope"], [(yang_schema, choices.PathStatusChoices.NOT_IN_SCHEMA)])


class FinderPageTest(TestCase):
    """The finder page builds one rule from several CLI lines and continues to Golden Config's rule form."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, devices = fixtures.create_lab_devices()
        fixtures.lab_rule(cls.platform, "ntp", fixtures.NTP)
        fixtures.discover(devices[0])
        cls.feature = ComplianceFeature.objects.create(name="NTP prefer", slug="ntp-prefer")

    def query(self, **extra):
        """The finder's query for two CLI lines on the lab platform."""
        return {"platform": self.platform.pk, "feature": self.feature.pk, "lines": "ntp servers\nhostname", **extra}

    def allow(self, *permissions):
        """Let the user search and pick the platform and feature."""
        self.add_permissions(
            f"{APP}.view_yangschema",
            f"{APP}.view_yangpath",
            "dcim.view_platform",
            "nautobot_golden_config.view_compliancefeature",
            *permissions,
        )

    def test_rule_form_url_fills_in_a_yang_rule(self):
        url = urlparse(rule_form_url(self.platform, self.feature, [fixtures.NTP, fixtures.HOSTNAME]))
        self.assertEqual(url.path, reverse("plugins:nautobot_golden_config:compliancerule_add"))
        self.assertEqual(
            parse_qs(url.query),
            {
                "platform": [str(self.platform.pk)],
                "feature": [str(self.feature.pk)],
                "config_type": ["json"],
                "custom_compliance": ["True"],
                "config_ordered": ["False"],
                "match_config": [f"{fixtures.NTP}\n{fixtures.HOSTNAME}"],
            },
        )

    def test_page_needs_permission_and_lists_paths_per_line(self):
        url = reverse(FINDER_URL)
        self.assertHttpStatus(self.client.get(url, self.query()), 403)
        self.add_permissions(f"{APP}.view_yangschema")
        # A platform the user may not view is not a valid choice, so nothing is searched.
        self.assertNotIn("searched", self.client.get(url, self.query()).context)
        self.allow()
        response = self.client.get(url, self.query())
        self.assertHttpStatus(response, 200)
        self.assertEqual([group["line"] for group in response.context["groups"]], ["ntp servers", "hostname"])
        self.assertBodyContains(response, 'name="path" value="lab-sys:system/ntp/server"')
        self.assertBodyContains(response, "You need permission to add compliance rules.")
        yang_schema = response.context["schemas"][0]
        ntp = models.YangPath.objects.get(yang_schema=yang_schema, path=fixtures.NTP)
        self.assertBodyContains(response, f'href="{models.module_source_url(yang_schema.pk, "lab-sys")}"')
        self.assertBodyContains(
            response, f'hx-get="{reverse(f"plugins:{APP}:yangpath_overview", kwargs={"pk": ntp.pk})}"'
        )

    def test_paths_the_user_may_not_view_are_not_listed(self):
        self.add_permissions(
            f"{APP}.view_yangschema", "dcim.view_platform", "nautobot_golden_config.view_compliancefeature"
        )
        response = self.client.get(reverse(FINDER_URL), self.query())
        self.assertHttpStatus(response, 200)
        rows = [row for group in response.context["groups"] for row in group["table"].data]
        self.assertFalse([row.path for row in rows if row.stored])
        self.assertNotIn("nb-overview-toggle", response.content.decode())

    def test_continue_opens_the_rule_form_with_every_ticked_path(self):
        self.allow("nautobot_golden_config.add_compliancerule")
        query = self.query(action="continue", path=[fixtures.NTP, fixtures.HOSTNAME])
        response = self.client.get(reverse(FINDER_URL), query)
        self.assertRedirects(
            response,
            rule_form_url(self.platform, self.feature, [fixtures.NTP, fixtures.HOSTNAME]),
            fetch_redirect_response=False,
        )

    def test_continue_explains_what_is_missing(self):
        cases = (
            ("no permission", (), self.query(action="continue", path=[fixtures.NTP]), "permission to add"),
            (
                "no feature",
                ("nautobot_golden_config.add_compliancerule",),
                self.query(action="continue", feature="", path=[fixtures.NTP]),
                "Choose the compliance feature",
            ),
            (
                "no path",
                ("nautobot_golden_config.add_compliancerule",),
                self.query(action="continue"),
                "Tick at least one path",
            ),
        )
        for name, permissions, query, message in cases:
            with self.subTest(name):
                self.allow(*permissions)
                response = self.client.get(reverse(FINDER_URL), query)
                self.assertHttpStatus(response, 200)
                self.assertBodyContains(response, message)

    def test_ticked_paths_stay_ticked_across_searches(self):
        self.allow()
        response = self.client.get(reverse(FINDER_URL), self.query(lines="hostname", path=[fixtures.NTP]))
        self.assertEqual(response.context["kept"], [fixtures.NTP])
        self.assertBodyContains(response, f'<input type="hidden" name="path" value="{fixtures.NTP}">')


class ComplianceRuleListButtonTest(TestCase):
    """Golden Config's compliance rule list links to the finder, or shows why the user cannot use it."""

    def test_button_needs_permission_to_add_rules_and_view_schemas(self):
        self.add_permissions("nautobot_golden_config.view_compliancerule")
        url = reverse("plugins:nautobot_golden_config:compliancerule_list")
        response = self.client.get(url)
        self.assertBodyContains(response, "You need permission to add compliance rules and view YANG schemas.")
        self.add_permissions("nautobot_golden_config.add_compliancerule", f"{APP}.view_yangschema")
        response = self.client.get(url)
        self.assertBodyContains(response, f'<a href="{reverse(FINDER_URL)}" class="btn btn-primary">')
