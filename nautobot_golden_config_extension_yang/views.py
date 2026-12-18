"""Views for nautobot_golden_config_extension_yang."""

import uuid
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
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

from nautobot_golden_config_extension_yang import choices, filters, forms, models, tables
from nautobot_golden_config_extension_yang.api import serializers
from nautobot_golden_config_extension_yang.reports import upgrade_impact

# The YANG tab lists a schema's config paths a page at a time.
PATHS_PER_PAGE = 50
PATH_COLUMNS = ["path", "status_label", "kind", "type", "detail"]
MODULE_COLUMNS = ["name", "revision", "source", "features", "deviations"]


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
    """Return the schema's module inventory as table rows, with whether discovery stored each module's source."""
    return [
        {
            "name": entry["name"],
            "revision": entry.get("revision", ""),
            "source": "Stored" if "sha256" in entry else "—",
            "features": ", ".join(entry.get("features", ())),
            "deviations": ", ".join(entry.get("deviations", ())),
        }
        for entry in sorted(yang_schema.modules, key=lambda entry: entry["name"])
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

    queryset = models.YangSchema.objects.select_related(
        "software_version__platform", "device_type", "discovered_from"
    ).annotate(path_count=Count("paths"))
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
                label="Modules",
                context_data_key="module_rows",
                columns=MODULE_COLUMNS,
                column_headers=["Module", "Revision", "Source", "Features", "Deviations"],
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


class YangPathUIViewSet(ObjectListViewMixin, ObjectDetailViewMixin):  # pylint: disable=abstract-method
    """The config paths discovery stored; read-only, because discovery replaces the rows."""

    queryset = models.YangPath.objects.select_related("yang_schema__software_version", "yang_schema__device_type")
    filterset_class = filters.YangPathFilterSet
    filterset_form_class = forms.YangPathFilterForm
    serializer_class = serializers.YangPathSerializer
    table_class = tables.YangPathTable
    action_buttons = ("export",)

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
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
        config_paths = selected.paths.order_by("path")
        if context["path_search"]:
            search = context["path_search"]
            config_paths = config_paths.filter(Q(path__icontains=search) | Q(description__icontains=search))
        page = Paginator(config_paths, PATHS_PER_PAGE).get_page(request.GET.get("page"))
        query = {"tab": "yang", "schema": selected.pk, "path": context["path_search"]}
        context.update(
            {
                "paths_page": page,
                "previous_page_query": urlencode({**query, "page": page.previous_page_number()})
                if page.has_previous()
                else "",
                "next_page_query": urlencode({**query, "page": page.next_page_number()}) if page.has_next() else "",
                "path_list_url": f"{reverse('plugins:nautobot_golden_config_extension_yang:yangpath_list')}?"
                + urlencode({"yang_schema": selected.pk}),
            }
        )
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
