"""Test the app's UI views for the records discovery writes."""

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from nautobot.apps.testing import TestCase, ViewTestCases
from nautobot.extras.models import Tag

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.tests import fixtures


class DiscoveredViewTestMixin:  # pylint: disable=too-few-public-methods
    """Setup shared by the views for records discovery writes."""

    @classmethod
    def setUpTestData(cls):  # pylint: disable=invalid-name
        """Create the records, and a tag for bulk edit to add."""
        fixtures.create_schemas()
        tag = Tag.objects.create(name="Reviewed")
        tag.content_types.add(ContentType.objects.get_for_model(cls.model))
        cls.bulk_edit_data = {"add_tags": [tag.pk]}

    def test_bulk_edit_objects_with_constrained_permission(self):
        self.skipTest(
            "Core's test constrains the permission on the first bulk edit field as a model field; bulk edit here "
            "changes only tags, which are not one."
        )


DISCOVERED_VIEW_TESTS = (
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.GetObjectNotesViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
    ViewTestCases.BulkEditObjectsViewTestCase,
)


class YangModuleViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """YangModule views."""

    model = models.YangModule


class YangSchemaViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """YangSchema views."""

    model = models.YangSchema

    def _tab_url(self, yang_schema, tab):
        return reverse(f"plugins:nautobot_golden_config_extension_yang:yangschema_{tab}", kwargs={"pk": yang_schema.pk})

    def test_module_source_opens_the_source_the_schema_compiled(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        name, _, sha256 = yang_schema.module_keys[0]
        url = models.module_source_url(yang_schema.pk, name)
        with self.subTest("A source the user may not view is not found"):
            self.assertHttpStatus(self.client.get(url), 404)
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangmodule")
        response = self.client.get(url)
        self.assertRedirects(response, models.YangModule.objects.get(sha256=sha256).get_absolute_url())
        with self.subTest("A module the schema does not compile is not found"):
            self.assertHttpStatus(self.client.get(models.module_source_url(yang_schema.pk, "lab-nope")), 404)

    def test_app_tabs_follow_core_tabs_with_counts(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        body = self.client.get(yang_schema.get_absolute_url()).content.decode()
        tabs = (self._tab_url(yang_schema, tab) for tab in ("rule_paths", "upgrade_impact", "modules", "compile_log"))
        positions = [body.index('#advanced"'), *(body.index(f'href="{url}"') for url in tabs)]
        self.assertEqual(positions, sorted(positions))
        for count in (len(yang_schema.path_status), len(yang_schema.modules)):
            with self.subTest(count=count):
                self.assertRegex(body, rf'<span class="badge[^"]*">\s*{count}\s*</span>')

    def test_modules_tab_searches_and_configures_columns(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        names = sorted(entry["name"] for entry in yang_schema.modules)
        response = self.client.get(self._tab_url(yang_schema, "modules"), {"tab": "modules", "q": names[0]})
        self.assertBodyContains(response, 'name="q"')
        self.assertTrue(response.context["module_table"].configurable)
        self.assertEqual(
            {row["name"] for row in response.context["module_table"].data},
            {name for name in names if names[0] in name},
        )

    def test_rule_paths_modules_and_compile_log_are_tabs(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        yang_schema.compile_log = "compiled with libyang"
        yang_schema.save()
        detail = self.client.get(yang_schema.get_absolute_url())
        self.assertHttpStatus(detail, 200)
        for tab in ("rule_paths", "modules", "compile_log"):
            self.assertBodyContains(detail, self._tab_url(yang_schema, tab))
        self.assertNotIn("compiled with libyang", detail.content.decode())
        for tab, text in (
            ("rule_paths", "srl_nokia-system:system/name0"),
            ("modules", "2025-10-31"),
            ("compile_log", "compiled with libyang"),
        ):
            with self.subTest(tab=tab):
                self.assertBodyContains(self.client.get(self._tab_url(yang_schema, tab), {"tab": tab}), text)

    def test_rule_path_status_reads_as_what_the_device_has(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        response = self.client.get(self._tab_url(yang_schema, "rule_paths"), {"tab": "rule_paths"})
        self.assertBodyContains(response, "Configured")

    def test_modules_are_paginated_and_link_stored_sources(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.view_yangschema",
            "nautobot_golden_config_extension_yang.view_yangmodule",
        )
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        stored = yang_schema.modules[0]
        extra = [{"name": f"vendor-{index:02}", "revision": "2024-01-01"} for index in range(29)]
        yang_schema.modules = [stored, *extra]
        yang_schema.save()
        response = self.client.get(self._tab_url(yang_schema, "modules"), {"tab": "modules", "per_page": 10})
        self.assertHttpStatus(response, 200)
        table = response.context["module_table"]
        self.assertEqual((len(table.page.object_list), table.paginator.num_pages), (10, 3))
        module = models.YangModule.objects.get(sha256=stored["sha256"])
        self.assertBodyContains(response, f'<a href="{module.get_absolute_url()}">{stored["name"]}</a>')
        self.assertBodyContains(response, "Not served")

    def test_list_links_each_schema_and_shows_badges(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        # List rows load over HTMX.
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangschema_list"), headers={"HX-Request": "true"}
        )
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, f'href="{yang_schema.get_absolute_url()}"')
        self.assertBodyContains(response, 'class="badge bg-success"')
        self.assertBodyContains(response, "gNMI")
        # The platforms' schemas have two or three config paths; the device type schema has none.
        self.assertEqual({row.path_count for row in response.context["table"].data}, {0, 2, 3})


class YangModuleListTest(TestCase):
    """The module list leaves out the large source field; the detail page shows it in a scrolling panel."""

    def test_detail_shows_the_source_in_a_scrolling_panel(self):
        fixtures.create_modules()
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangmodule")
        module = models.YangModule.objects.first()
        response = self.client.get(module.get_absolute_url())
        self.assertHttpStatus(response, 200)
        self.assertBodyContains(response, '<pre class="gcyang-scrolling-code">')
        # The stylesheet is in the page's <head>, which `assertBodyContains` does not search.
        self.assertIn("nautobot_golden_config_extension_yang/css/yang.css", response.content.decode())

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
    filter_on_field = "path"
    sort_on_field = "kind"

    def test_table_with_indentation_is_removed_on_filter_or_sort(self):
        """As Nautobot's own test for the location tree, whose rows indent the same way."""
        self.user.is_superuser = True
        self.user.save()
        with self.subTest("Assert indentation is present"):
            response = self.client.get(self._get_url("list"), headers={"HX-Request": "true"})
            self.assertBodyContains(response, "nb-subtree")
        with self.subTest("Assert indentation is removed on filters other than tree filters"):
            paths = self._get_queryset().filter(parent__isnull=False).values_list("path", flat=True)[:5]
            response = self.client.get(self._get_url("list"), {"path": list(paths)}, headers={"HX-Request": "true"})
            self.assertNotIn("nb-subtree", response.content.decode(response.charset))
        with self.subTest("Assert indentation is removed on sort"):
            response = self.client.get(self._get_url("list"), {"sort": "kind"}, headers={"HX-Request": "true"})
            self.assertNotIn("nb-subtree", response.content.decode(response.charset))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_overview_shows_the_description(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangpath")
        yang_path = models.YangPath.objects.exclude(description="").first()
        url = reverse("plugins:nautobot_golden_config_extension_yang:yangpath_overview", kwargs={"pk": yang_path.pk})
        self.assertBodyContains(self.client.get(url, headers={"HX-Request": "true"}), yang_path.description)

    def test_module_links_to_its_source(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangpath")
        yang_path = models.YangPath.objects.first()
        link = f'<a href="{yang_path.module_source_url}"'
        self.assertBodyContains(self.client.get(yang_path.get_absolute_url()), link)
        listing = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangpath_list"),
            {"path": yang_path.path},
            headers={"HX-Request": "true"},
        )
        self.assertBodyContains(listing, link)

    def test_top_level_list_expands_to_children(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangpath")
        root = models.YangPath.objects.filter(parent=None).first()
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangpath_list"),
            {"max_depth": 1},
            headers={"HX-Request": "true"},
        )
        self.assertHttpStatus(response, 200)
        self.assertEqual({row.parent for row in response.context["table"].data}, {None})
        children_url = reverse(
            "plugins:nautobot_golden_config_extension_yang:yangpath_children", kwargs={"pk": root.pk}
        )
        self.assertBodyContains(response, f'hx-get="{children_url}"')

        response = self.client.get(children_url)
        self.assertHttpStatus(response, 200)
        self.assertEqual(
            {row.path for row in response.context["table"].data}, set(root.children.values_list("path", flat=True))
        )
        # A child shows its own segment, indented one level.
        self.assertBodyContains(response, '<span class="nb-subtree"></span>')
        self.assertBodyContains(response, f"<code>{root.children.first().node_name}</code>")

    def test_other_filters_list_full_paths(self):
        self.add_permissions("nautobot_golden_config_extension_yang.view_yangpath")
        response = self.client.get(
            reverse("plugins:nautobot_golden_config_extension_yang:yangpath_list"),
            {"q": "name0"},
            headers={"HX-Request": "true"},
        )
        self.assertBodyContains(response, "<code>srl_nokia-system:system/name0</code>")
        self.assertNotContains(response, "nb-subtree-expandable")
