"""Views for nautobot_golden_config_extension_yang."""

import uuid
from urllib.parse import urlencode

from django.db.models import Count, Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import format_html
from django_tables2 import RequestConfig
from nautobot.apps.templatetags import badge
from nautobot.apps.ui import (
    DistinctViewTab,
    ObjectDetailContent,
    ObjectFieldsPanel,
    ObjectsTablePanel,
    ObjectTextPanel,
    SectionChoices,
    Tab,
)
from nautobot.apps.views import (
    EnhancedPaginator,
    ObjectBulkDestroyViewMixin,
    ObjectBulkUpdateViewMixin,
    ObjectChangeLogViewMixin,
    ObjectDestroyViewMixin,
    ObjectDetailViewMixin,
    ObjectListViewMixin,
    ObjectNotesViewMixin,
    ObjectOverviewViewMixin,
    ObjectView,
    get_obj_from_context,
    get_paginate_count,
)
from nautobot.dcim.models import SoftwareVersion
from nautobot.dcim.views import SoftwareVersionUIViewSet
from rest_framework.decorators import action
from rest_framework.response import Response

from nautobot_golden_config_extension_yang import filters, forms, models, tables
from nautobot_golden_config_extension_yang.api import serializers
from nautobot_golden_config_extension_yang.reports import upgrade_impact

MODULE_SEARCH_KEYS = ("name", "revision", "deviations")


def path_rows(yang_schema: models.YangSchema) -> list[dict]:
    """Return the schema's rule path statuses as table rows, sorted by path."""
    return [
        {
            "path": path,
            "status": entry.get("status", ""),
            "kind": entry.get("kind", ""),
            "type": entry.get("type", ""),
            "detail": entry.get("detail", ""),
        }
        for path, entry in sorted(yang_schema.path_status.items())
    ]


def module_rows(yang_schema: models.YangSchema, user) -> list[dict]:
    """Return the schema's module inventory as table rows, linking each stored source the user may view."""
    urls = {
        (name, sha256): reverse("plugins:nautobot_golden_config_extension_yang:yangmodule", kwargs={"pk": pk})
        for pk, name, sha256 in models.YangModule.objects.restrict(user, "view")
        .filter(sha256__in=[entry["sha256"] for entry in yang_schema.modules if "sha256" in entry])
        .values_list("pk", "name", "sha256")
    }
    return [
        {
            "name": entry["name"],
            "url": urls.get((entry["name"], entry.get("sha256"))),
            "revision": entry.get("revision", ""),
            "source": "Stored" if "sha256" in entry else "Not served",
            "features": ", ".join(entry.get("features", ())),
            "deviations": ", ".join(entry.get("deviations", ())),
        }
        for entry in sorted(yang_schema.modules, key=lambda entry: entry["name"])
    ]


def with_children():
    """An annotation: whether a path has paths below it."""
    return Exists(models.YangPath.objects.filter(parent=OuterRef("pk")))


class CountedTab(DistinctViewTab):
    """A distinct view tab whose label shows a count, for counts that are not of a related manager."""

    def __init__(self, *, count, **kwargs):
        """Take `count`, a function of the detail view's object, besides the tab's own arguments."""
        self.count = count
        super().__init__(**kwargs)

    def render_label(self, context):
        """Show the count in a badge after the label, as core does for related objects."""
        count = self.count(get_obj_from_context(context))
        if not count:
            return super().render_label(context)
        return format_html(
            "{} {}", self.label, render_to_string("utilities/templatetags/badge.html", badge(count, True))
        )


class ScrollingCodePanel(ObjectTextPanel):
    """A code panel of fixed height that scrolls, for text as long as a module source."""

    body_content_template_path = "nautobot_golden_config_extension_yang/inc/scrolling_code.html"


class YangPathFieldsPanel(ObjectFieldsPanel):
    """The fields of a path, with its module linked to the module's source."""

    def render_value(self, key, value, context):
        """Link the module to the source its schema compiled."""
        if key == "module":
            return format_html('<a href="{}">{}</a>', context["object"].module_source_url, value)
        return super().render_value(key, value, context)


class DiscoveredObjectViewSet(  # pylint: disable=abstract-method  # no single-object edit, so no edit form
    ObjectListViewMixin,
    ObjectDetailViewMixin,
    ObjectDestroyViewMixin,
    ObjectBulkDestroyViewMixin,
    ObjectBulkUpdateViewMixin,
    ObjectChangeLogViewMixin,
    ObjectNotesViewMixin,
):
    """Views for records that discovery writes: list, detail, delete, and a bulk edit of tags and custom fields."""

    action_buttons = ("export",)


class YangModuleUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for YangModule."""

    queryset = models.YangModule.objects.all()
    filterset_class = filters.YangModuleFilterSet
    filterset_form_class = forms.YangModuleFilterForm
    serializer_class = serializers.YangModuleSerializer
    table_class = tables.YangModuleTable
    bulk_update_form_class = forms.YangModuleBulkEditForm

    def get_queryset(self):
        """Leave the module source out of the list; only the detail page shows it."""
        queryset = super().get_queryset()
        if self.action == "list":
            return queryset.defer("source")
        return queryset

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100, section=SectionChoices.FULL_WIDTH, fields="__all__", exclude_fields=["source"]
            ),
            ScrollingCodePanel(
                weight=200,
                section=SectionChoices.FULL_WIDTH,
                label="Source",
                object_field="source",
                render_as=ObjectTextPanel.RenderOptions.CODE,
            ),
        ],
    )


class YangSchemaUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for YangSchema."""

    queryset = models.YangSchema.objects.select_related("software_version__platform", "device_type", "discovered_from")
    filterset_class = filters.YangSchemaFilterSet
    filterset_form_class = forms.YangSchemaFilterForm
    serializer_class = serializers.YangSchemaSerializer
    table_class = tables.YangSchemaTable
    bulk_update_form_class = forms.YangSchemaBulkEditForm

    def get_queryset(self):
        """Count each schema's config paths for the list only."""
        queryset = super().get_queryset()
        if self.action == "list":
            return queryset.annotate(path_count=Count("paths"))
        return queryset

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100,
                section=SectionChoices.FULL_WIDTH,
                fields=[
                    "software_version",
                    "device_type",
                    "protocol",
                    "protocols",
                    "compile_status",
                    "missing_imports",
                    "discovered_at",
                    "discovered_from",
                    "fingerprint",
                ],
            ),
        ],
        extra_tabs=[
            CountedTab(
                weight=Tab.WEIGHT_CHANGELOG_TAB + 100,
                tab_id="rule_paths",
                label="Rule Paths",
                url_name="plugins:nautobot_golden_config_extension_yang:yangschema_rule_paths",
                count=lambda yang_schema: len(yang_schema.path_status),
                panels=[
                    ObjectsTablePanel(
                        weight=100,
                        section=SectionChoices.FULL_WIDTH,
                        table_title="Rule Paths",
                        context_table_key="rule_path_table",
                        include_paginator=True,
                        enable_related_link=False,
                        add_button_route=None,
                    ),
                ],
            ),
            DistinctViewTab(
                weight=Tab.WEIGHT_CHANGELOG_TAB + 200,
                tab_id="upgrade_impact",
                label="Upgrade Impact",
                url_name="plugins:nautobot_golden_config_extension_yang:yangschema_upgrade_impact",
            ),
            CountedTab(
                weight=Tab.WEIGHT_CHANGELOG_TAB + 300,
                tab_id="modules",
                label="Modules",
                url_name="plugins:nautobot_golden_config_extension_yang:yangschema_modules",
                count=lambda yang_schema: yang_schema.module_count,
                panels=[
                    ObjectsTablePanel(
                        weight=100,
                        section=SectionChoices.FULL_WIDTH,
                        table_title="Modules",
                        context_table_key="module_table",
                        include_paginator=True,
                        enable_related_link=False,
                        add_button_route=None,
                        header_extra_content_template_path=(
                            "nautobot_golden_config_extension_yang/inc/module_search.html"
                        ),
                    ),
                ],
            ),
            DistinctViewTab(
                weight=Tab.WEIGHT_CHANGELOG_TAB + 400,
                tab_id="compile_log",
                label="Compile Log",
                url_name="plugins:nautobot_golden_config_extension_yang:yangschema_compile_log",
                panels=[
                    ObjectTextPanel(
                        weight=100,
                        section=SectionChoices.FULL_WIDTH,
                        label="Compile Log",
                        object_field="compile_log",
                        render_as=ObjectTextPanel.RenderOptions.CODE,
                    ),
                ],
            ),
        ],
    )

    def get_extra_context(self, request, instance=None):
        """Add the rows of the tab being shown: the rule paths, or the module table."""
        context = super().get_extra_context(request, instance)
        if instance is not None and self.action == "rule_paths":
            context["rule_path_table"] = tables.RulePathTable(path_rows(instance), user=request.user)
        if instance is not None and self.action == "modules":
            rows = module_rows(instance, request.user)
            search = request.GET.get("q", "").strip().lower()
            if search:
                # Not features: SR Linux reports every feature under every module, so most modules would match.
                rows = [row for row in rows if any(search in row[key].lower() for key in MODULE_SEARCH_KEYS)]
            context["module_table"] = tables.YangSchemaModuleTable(rows, user=request.user, configurable=True)
        return context

    @action(detail=True, url_path="rule-paths", url_name="rule_paths", custom_view_base_action="view")
    def rule_paths(self, request, *args, **kwargs):
        """The Rule Paths tab."""
        return Response({})

    @action(detail=True, url_path="modules", custom_view_base_action="view")
    def modules(self, request, *args, **kwargs):
        """The Modules tab."""
        return Response({})

    @action(detail=True, url_path="compile-log", url_name="compile_log", custom_view_base_action="view")
    def compile_log(self, request, *args, **kwargs):
        """The Compile Log tab."""
        return Response({})


class YangPathUIViewSet(  # pylint: disable=abstract-method
    ObjectListViewMixin, ObjectDetailViewMixin, ObjectOverviewViewMixin
):
    """The config paths discovery stored; read-only, because discovery replaces the rows."""

    # What a row expands to in the CLI-to-Path Finder's results.
    overview_fields = {"description": None, "kind": None, "type": None, "module": None, "yang_schema": None}

    queryset = models.YangPath.objects.select_related("yang_schema__software_version", "yang_schema__device_type")
    filterset_class = filters.YangPathFilterSet
    filterset_form_class = forms.YangPathFilterForm
    serializer_class = serializers.YangPathSerializer
    table_class = tables.YangPathTable
    action_buttons = ("export",)
    # These filters pick whole trees or branches, so the rows keep their tree indentation.
    tree_filters = frozenset({"platform", "software_version", "yang_schema", "subtree", "max_depth"})

    def get_queryset(self):
        """Mark which rows have children, for the tree's expand buttons, in the same query."""
        queryset = super().get_queryset()
        if self.action in ("list", "children"):
            return queryset.annotate(has_children=with_children())
        return queryset

    def filter_queryset(self, queryset):
        """Keep the tree when only tree-preserving filters are set; any other filter lists full paths."""
        queryset = super().filter_queryset(queryset)
        if set(self.filter_params) <= self.tree_filters:
            self.hide_hierarchy_ui = False
        return queryset

    def get_extra_context(self, request, instance=None):
        """Let rows expand when the list or a node's children show the tree."""
        context = super().get_extra_context(request, instance)
        if self.action in ("list", "children") and not self.hide_hierarchy_ui:
            context["table_expandable"] = True
        return context

    @action(detail=True, custom_view_base_action="view")
    def children(self, request, *args, **kwargs):
        """The rows directly below one path, a page at a time, for its expand button."""
        instance = self.get_object()
        children = instance.children.restrict(request.user, "view").annotate(has_children=with_children())
        table = self.table_class(children, user=request.user, hide_hierarchy_ui=False, configurable=True)
        per_page = get_paginate_count(request)
        RequestConfig(request, {"paginator_class": EnhancedPaginator, "per_page": per_page}).configure(table)
        return Response(
            {
                "instance": instance,
                "request": request,
                "next_page_url": reverse(
                    "plugins:nautobot_golden_config_extension_yang:yangpath_children", kwargs={"pk": instance.pk}
                ),
                "table_inc_template": "components/htmx/subtree_children.html",
                "template": "panel_table.html",
                "table": table,
                "table_expandable": True,
                "tree_depth": instance.ancestors().count() + 1,
                "additional_count": max(0, children.count() - per_page * table.page.number),
            }
        )

    object_detail_content = ObjectDetailContent(
        panels=[
            YangPathFieldsPanel(
                weight=100,
                section=SectionChoices.FULL_WIDTH,
                fields=["path", "kind", "type", "module", "description", "yang_schema"],
            ),
        ]
    )


class SoftwareVersionYangView(ObjectView):
    """The YANG tab of a Software Version: its schemas, rule path status, and its config paths."""

    queryset = SoftwareVersion.objects.all()
    template_name = "nautobot_golden_config_extension_yang/softwareversion_yang.html"

    def get_extra_context(self, request, instance):
        """Add the version's schemas, and the rule paths and a page of config paths of the selected one."""
        context = super().get_extra_context(request, instance)
        context["can_view_schemas"] = request.user.has_perm("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schemas = list(
            models.YangSchema.objects.restrict(request.user, "view")
            .filter(software_version=instance)
            .select_related("software_version__platform", "device_type", "discovered_from")
            .annotate(path_count=Count("paths"))
        )
        selected = next((s for s in yang_schemas if str(s.pk) == request.GET.get("schema")), None)
        if selected is None and yang_schemas:
            selected = yang_schemas[0]
        context.update(
            {
                "active_tab": "yang",
                "object_detail_content": SoftwareVersionUIViewSet.object_detail_content,
                "verbose_name": SoftwareVersion._meta.verbose_name,
                "selected": selected,
                "path_search": request.GET.get("path", "").strip(),
            }
        )
        if selected is None:
            return context
        context["schema_table"] = tables.YangSchemaTable(
            yang_schemas,
            user=request.user,
            configurable=False,
            exclude=("pk", "platform", "actions"),
            extra_columns=[("choose", tables.schema_choice_column(selected.pk, several=len(yang_schemas) > 1))],
            orderable=False,
        )
        context["rule_path_table"] = tables.RulePathTable(path_rows(selected), user=request.user)
        config_paths = selected.paths.restrict(request.user, "view").order_by("path")
        if context["path_search"]:
            search = context["path_search"]
            config_paths = config_paths.filter(Q(path__icontains=search) | Q(description__icontains=search))
        path_table = tables.YangPathTable(
            config_paths, user=request.user, hide_hierarchy_ui=True, configurable=False, orderable=False
        )
        # A flat, searchable list: full paths, not the tree's node names.
        path_table.columns.show("path")
        path_table.columns.show("description")
        path_table.columns.hide("name")
        path_table.columns.hide("yang_schema")
        RequestConfig(
            request, {"paginator_class": EnhancedPaginator, "per_page": get_paginate_count(request)}
        ).configure(path_table)
        context.update(
            {
                "path_table": path_table,
                "path_list_url": f"{reverse('plugins:nautobot_golden_config_extension_yang:yangpath_list')}?"
                + urlencode({"yang_schema": selected.pk, "max_depth": 1}),
            }
        )
        return context


class YangSchemaModuleSourceView(ObjectView):
    """Open the stored source of one module that a schema compiled, for links from its paths."""

    queryset = models.YangSchema.objects.all()

    def get(self, request, *args, **kwargs):
        """Redirect to the module's source, or 404 when the schema has none the user may view."""
        instance = get_object_or_404(self.queryset, pk=kwargs["pk"])
        module = kwargs["module"]
        hashes = [entry["sha256"] for entry in instance.modules if entry["name"] == module and "sha256" in entry]
        source = models.YangModule.objects.restrict(request.user, "view").filter(name=module, sha256__in=hashes)
        return redirect(get_object_or_404(source[:1]))


class YangSchemaUpgradeImpactView(ObjectView):
    """Compare a schema with another version's schema of the same platform, and pre-flight the source's devices."""

    queryset = models.YangSchema.objects.select_related("software_version__platform")
    template_name = "nautobot_golden_config_extension_yang/yangschema_upgrade_impact.html"

    def get_extra_context(self, request, instance):
        """Add the target choices and, when a target is chosen, the impact report."""
        context = super().get_extra_context(request, instance)
        targets = (
            models.YangSchema.objects.restrict(request.user, "view")
            .filter(software_version__platform=instance.software_version.platform_id)
            .exclude(pk=instance.pk)
            .select_related("software_version", "device_type")
        )
        context.update(
            {
                "active_tab": "upgrade_impact",
                "object_detail_content": YangSchemaUIViewSet.object_detail_content,
                "verbose_name": models.YangSchema._meta.verbose_name,
                "targets": targets,
            }
        )
        target_pk = request.GET.get("target")
        if target_pk:
            try:
                target_pk = uuid.UUID(target_pk)
            except ValueError as error:
                raise Http404("No such YANG schema.") from error
            context["impact"] = upgrade_impact(instance, get_object_or_404(targets, pk=target_pk), request.user)
        return context
