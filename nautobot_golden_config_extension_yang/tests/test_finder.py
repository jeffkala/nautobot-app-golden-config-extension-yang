"""Test the CLI-to-Path Finder: reviewed mappings, schema search, and links to Golden Config's rule form."""

from urllib.parse import parse_qs, urlparse

from django.core.cache import cache
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Manufacturer, Platform

from nautobot_golden_config_extension_yang import choices
from nautobot_golden_config_extension_yang.finder import find_paths, words
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tool_views import rule_form_url

FINDER_URL = "plugins:nautobot_golden_config_extension_yang:cli_path_finder"


class FinderTest(TestCase):
    """CLI lines find reviewed paths without a schema; keywords search the discovered schemas."""

    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="Finder Vendor")
        cls.srl = Platform.objects.create(name="SR Linux", network_driver="nokia_srl", manufacturer=manufacturer)
        cls.platform, devices = fixtures.create_lab_devices()
        fixtures.lab_rule(cls.platform, "ntp", fixtures.NTP)
        fixtures.discover(devices[0])

    def setUp(self):
        super().setUp()
        cache.clear()

    def find(self, platform, text):
        """Find paths as a user who may view YANG schemas."""
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        return find_paths(platform, text, self.user)

    def test_words_drop_verbs_and_values(self):
        self.assertEqual(
            words('set / system banner login-banner "Authorized access only."'), {"system", "banner", "login-banner"}
        )

    def test_cli_line_finds_reviewed_native_and_openconfig_paths(self):
        matches = {match.path: match for match in self.find(self.srl, "set / system ntp server 192.0.2.1")}
        self.assertEqual(matches["openconfig-system:system/ntp"].source, "reviewed")
        self.assertIn("native", {match.family for match in matches.values()})
        self.assertEqual(self.find(self.srl, "set /"), [])

    def test_keywords_search_the_schema_with_discovery_status(self):
        first = self.find(self.platform, "ntp server")[0]
        self.assertEqual((first.path, first.source, first.status), ("lab-sys:system/ntp/server", "schema", ""))
        ntp = self.find(self.platform, "ntp")[0]
        self.assertEqual((ntp.path, ntp.status), (fixtures.NTP, choices.PathStatusChoices.VERIFIED))

    def test_schema_search_uses_only_schemas_the_user_may_view(self):
        matches = find_paths(self.platform, "ntp server", self.user)
        self.assertEqual([match for match in matches if match.source == "schema"], [])

    def test_create_rule_opens_golden_configs_form_filled_in(self):
        url = urlparse(rule_form_url(self.platform, fixtures.NTP))
        self.assertEqual(url.path, reverse("plugins:nautobot_golden_config:compliancerule_add"))
        self.assertEqual(
            parse_qs(url.query),
            {
                "platform": [str(self.platform.pk)],
                "config_type": ["json"],
                "custom_compliance": ["True"],
                "config_ordered": ["False"],
                "match_config": [fixtures.NTP],
            },
        )

    def test_finder_page_needs_permission_and_links_rules_for_those_who_can_add_them(self):
        url = reverse(FINDER_URL)
        query = {"platform": self.platform.pk, "q": "ntp server"}
        self.assertHttpStatus(self.client.get(url, query), 403)
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        # A platform the user may not view is not a valid choice, so nothing is searched.
        self.assertNotIn("searched", self.client.get(url, query).context)
        self.add_permissions("dcim.view_platform")
        response = self.client.get(url, query)
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, "lab-sys:system/ntp/server")
        self.assertNotIn(rule_form_url(self.platform, "lab-sys:system/ntp/server"), response.content.decode())
        self.assertBodyContains(response, "You need permission to add compliance rules.")
        self.add_permissions("nautobot_golden_config.add_compliancerule")
        response = self.client.get(url, query)
        self.assertIn(
            rule_form_url(self.platform, "lab-sys:system/ntp/server").replace("&", "&amp;"), response.content.decode()
        )
