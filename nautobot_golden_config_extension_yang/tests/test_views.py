"""Test the app's UI views for the records discovery writes."""

from django.urls import reverse
from nautobot.apps.testing import TestCase, ViewTestCases

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.tests import fixtures


class DiscoveredViewTestMixin:  # pylint: disable=too-few-public-methods
    """Setup shared by the views for records discovery writes."""

    @classmethod
    def setUpTestData(cls):  # pylint: disable=invalid-name
        """Create the records."""
        fixtures.create_schemas()


DISCOVERED_VIEW_TESTS = (
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.GetObjectNotesViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
)


class YangModuleViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """YangModule views."""

    model = models.YangModule


class YangSchemaViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """YangSchema views."""

    model = models.YangSchema

    def test_detail_lists_modules_and_rule_paths(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        response = self.client.get(yang_schema.get_absolute_url())
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, "srl_nokia-system:system/name0")
        self.assertBodyContains(response, "Verified")
        self.assertBodyContains(response, "2025-10-31")

    def test_list_links_each_schema_and_shows_badges(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        # List rows load over HTMX.
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangschema_list"), headers={"HX-Request": "true"}
        )
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, f'href="{yang_schema.get_absolute_url()}"')
        self.assertBodyContains(response, '<span class="badge bg-success">OK</span>')
        self.assertBodyContains(response, '<span class="badge bg-info">gNMI</span>')
        # The platforms' schemas have two or three config paths; the device type schema has none.
        self.assertEqual({row.path_count for row in response.context["table"].data}, {0, 2, 3})


class YangModuleListTest(TestCase):
    """The module list leaves out the large source field."""

    def test_list_defers_the_source(self):
        fixtures.create_modules()
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangmodule")
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangmodule_list"), headers={"HX-Request": "true"}
        )
        self.assertHttpStatus(response, 200)
        self.assertEqual(len(response.context["table"].data), models.YangModule.objects.count())
        for module in response.context["table"].data:
            self.assertIn("source", module.get_deferred_fields())


class YangPathViewTest(  # pylint: disable=too-many-ancestors
    ViewTestCases.ListObjectsViewTestCase,
    ViewTestCases.GetObjectViewTestCase,
):
    """YangPath list and detail views."""

    model = models.YangPath

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()
