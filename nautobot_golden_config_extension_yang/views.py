"""Views for nautobot_golden_config_extension_yang."""

import uuid

from django.http import Http404
from django.shortcuts import get_object_or_404
from nautobot.apps.ui import (
    DataTablePanel,
    DistinctViewTab,
    ObjectDetailContent,
    ObjectFieldsPanel,
    ObjectTextPanel,
    SectionChoices,
)
from nautobot.apps.views import (
    ObjectBulkDestroyViewMixin,
    ObjectChangeLogViewMixin,
    ObjectDestroyViewMixin,
    ObjectDetailViewMixin,
    ObjectListViewMixin,
    ObjectNotesViewMixin,
    ObjectView,
)
from nautobot.dcim.models import SoftwareVersion
from nautobot.dcim.views import SoftwareVersionUIViewSet
from yang_adapters import paths, schema

from nautobot_golden_config_extension_yang import choices, filters, forms, models, tables
from nautobot_golden_config_extension_yang.api import serializers
from nautobot_golden_config_extension_yang.reports import upgrade_impact
from nautobot_golden_config_extension_yang.schema_index import path_tree, schema_index

# Paths matched by a search are listed flat; beyond this many, the search should be narrowed.
MAX_SEARCH_RESULTS = 500
PATH_COLUMNS = ["path", "status_label", "kind", "type", "detail"]
MODULE_COLUMNS = ["name", "revision", "features", "deviations"]


def path_rows(yang_schema: models.YangSchema) -> list[dict]:
    """Return the schema's rule path statuses as table rows, sorted by path, with each status and its label."""
    labels = dict(choices.PathStatusChoices.CHOICES)
    return [
        {
            "path": path,
            "status": entry.get("status", ""),
            "status_label": labels.get(entry.get("status"), entry.get("status", "")),
            "kind": entry.get("kind", ""),
            "type": entry.get("type", ""),
            "detail": entry.get("detail", ""),
        }
        for path, entry in sorted(yang_schema.path_status.items())
    ]


def module_rows(yang_schema: models.YangSchema) -> list[dict]:
    """Return the schema's in-scope modules as table rows."""
    return [
        {
            "name": entry["name"],
            "revision": entry.get("revision", ""),
            "features": ", ".join(entry.get("features", ())),
            "deviations": ", ".join(entry.get("deviations", ())),
        }
        for entry in sorted(yang_schema.modules, key=lambda entry: entry["name"])
        if "sha256" in entry
    ]


class DiscoveredObjectViewSet(  # pylint: disable=abstract-method  # no edit mixin, so no form processing
    ObjectListViewMixin,
    ObjectDetailViewMixin,
    ObjectDestroyViewMixin,
    ObjectBulkDestroyViewMixin,
    ObjectChangeLogViewMixin,
    ObjectNotesViewMixin,
):
    """Views for records that discovery writes: list, detail and delete, no create or edit."""

    action_buttons = ("export",)


class YangModuleUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for YangModule."""

    queryset = models.YangModule.objects.all()
    filterset_class = filters.YangModuleFilterSet
    filterset_form_class = forms.YangModuleFilterForm
    serializer_class = serializers.YangModuleSerializer
    table_class = tables.YangModuleTable

    def get_queryset(self):
        """Leave the module source out of the list; only the detail page shows it."""
        queryset = super().get_queryset()
        if self.action == "list":
            return queryset.defer("source")
        return queryset

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100, section=SectionChoices.LEFT_HALF, fields="__all__", exclude_fields=["source"]
            ),
            ObjectTextPanel(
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

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100,
                section=SectionChoices.LEFT_HALF,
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
            DataTablePanel(
                weight=100,
                section=SectionChoices.RIGHT_HALF,
                label="Modules in Scope",
                context_data_key="module_rows",
                columns=MODULE_COLUMNS,
                column_headers=["Module", "Revision", "Features", "Deviations"],
            ),
            DataTablePanel(
                weight=200,
                section=SectionChoices.FULL_WIDTH,
                label="Rule Paths",
                context_data_key="path_rows",
                columns=PATH_COLUMNS,
                column_headers=["Path", "Status", "Kind", "Type", "Detail"],
            ),
            ObjectTextPanel(
                weight=300,
                section=SectionChoices.FULL_WIDTH,
                label="Compile Log",
                object_field="compile_log",
                render_as=ObjectTextPanel.RenderOptions.CODE,
            ),
        ],
        extra_tabs=[
            DistinctViewTab(
                weight=1000,
                tab_id="upgrade_impact",
                label="Upgrade Impact",
                url_name="plugins:nautobot_golden_config_extension_yang:yangschema_upgrade_impact",
            ),
        ],
    )

    def get_extra_context(self, request, instance=None):
        """Add the rows of the module and rule path tables."""
        context = super().get_extra_context(request, instance)
        if instance is not None and self.action == "retrieve":
            context["module_rows"] = module_rows(instance)
            context["path_rows"] = path_rows(instance)
        return context


class SoftwareVersionYangView(ObjectView):
    """The YANG tab of a Software Version: its schemas, rule path status and path browser."""

    queryset = SoftwareVersion.objects.all()
    template_name = "nautobot_golden_config_extension_yang/softwareversion_yang.html"

    def get_extra_context(self, request, instance):
        """Add the version's schemas, and the rule paths and the path browser of the selected one."""
        context = super().get_extra_context(request, instance)
        context["can_view_schemas"] = request.user.has_perm("nautobot_golden_config_extension_yang.view_yangschema")
        yang_schemas = list(
            models.YangSchema.objects.restrict(request.user, "view")
            .filter(software_version=instance)
            .select_related("device_type", "discovered_from")
        )
        selected = next((s for s in yang_schemas if str(s.pk) == request.GET.get("schema")), None)
        if selected is None and yang_schemas:
            selected = yang_schemas[0]
        context.update(
            {
                "active_tab": "yang",
                "object_detail_content": SoftwareVersionUIViewSet.object_detail_content,
                "verbose_name": SoftwareVersion._meta.verbose_name,
                "yang_schemas": yang_schemas,
                "selected": selected,
                "path_search": request.GET.get("path", "").strip(),
            }
        )
        if selected is None:
            return context
        context["path_rows"] = path_rows(selected)
        context["module_count"] = len(selected.modules)
        context["in_scope_count"] = len(selected.module_keys)
        index = schema_index(selected)
        if context["path_search"]:
            matches = sorted(path for path in index if context["path_search"] in path)
            context["path_matches"] = [index[path] for path in matches[:MAX_SEARCH_RESULTS]]
            context["path_match_count"] = len(matches)
        else:
            # Browse the modules the rule and catalog paths start in, not every module the schema compiles.
            roots = set()
            for path in selected.path_status:
                try:
                    roots.add(paths.parse(path)[0].module)
                except paths.PathError:
                    continue
            browsed = {}
            for name in sorted(roots):
                browsed.update(schema.module_paths(index, name))
            context["browsed_modules"] = sorted(roots)
            context["path_tree"] = path_tree(browsed)
        return context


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
