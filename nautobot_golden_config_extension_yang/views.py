"""Views for nautobot_golden_config_extension_yang."""

import uuid

from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import View
from django_tables2 import RequestConfig
from nautobot.apps.ui import (
    DistinctViewTab,
    ObjectDetailContent,
    ObjectFieldsPanel,
    ObjectsTablePanel,
    ObjectTextPanel,
    SectionChoices,
)
from nautobot.apps.views import (
    EnhancedPaginator,
    NautobotUIViewSet,
    ObjectBulkDestroyViewMixin,
    ObjectChangeLogViewMixin,
    ObjectDestroyViewMixin,
    ObjectDetailViewMixin,
    ObjectListViewMixin,
    ObjectNotesViewMixin,
    ObjectView,
    get_paginate_count,
)
from nautobot.core.views.mixins import ObjectPermissionRequiredMixin
from nautobot.dcim.models import SoftwareVersion
from nautobot.dcim.views import SoftwareVersionUIViewSet
from yang_adapters import schema

from nautobot_golden_config_extension_yang import choices, filters, forms, models, tables
from nautobot_golden_config_extension_yang.api import serializers
from nautobot_golden_config_extension_yang.reports import upgrade_impact
from nautobot_golden_config_extension_yang.schema_index import path_tree, schema_index

# Paths matched by a search are listed flat; beyond this many, the search should be narrowed.
MAX_SEARCH_RESULTS = 500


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
    lookup_field = "pk"


class YangModuleUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for YangModule."""

    queryset = models.YangModule.objects.all()
    filterset_class = filters.YangModuleFilterSet
    filterset_form_class = forms.YangModuleFilterForm
    serializer_class = serializers.YangModuleSerializer
    table_class = tables.YangModuleTable

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100, section=SectionChoices.LEFT_HALF, fields="__all__", exclude_fields=["source"]
            ),
            ObjectsTablePanel(
                weight=100,
                section=SectionChoices.RIGHT_HALF,
                table_class=tables.SchemaMemberTable,
                table_filter="module",
                table_title="Schema sets",
                exclude_columns=["module"],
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


class SchemaSetUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for SchemaSet."""

    queryset = models.SchemaSet.objects.select_related("discovered_from")
    filterset_class = filters.SchemaSetFilterSet
    filterset_form_class = forms.SchemaSetFilterForm
    serializer_class = serializers.SchemaSetSerializer
    table_class = tables.SchemaSetTable

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100, section=SectionChoices.LEFT_HALF, fields="__all__", exclude_fields=["compile_log"]
            ),
            ObjectsTablePanel(
                weight=100,
                section=SectionChoices.RIGHT_HALF,
                table_class=tables.SchemaBindingTable,
                table_filter="schema_set",
                exclude_columns=["schema_set"],
                select_related_fields=["software_version__platform", "device_type"],
            ),
            ObjectsTablePanel(
                weight=200,
                section=SectionChoices.FULL_WIDTH,
                table_class=tables.TrackedPathTable,
                table_filter="schema_set",
                exclude_columns=["schema_set"],
            ),
            ObjectTextPanel(
                weight=300,
                section=SectionChoices.FULL_WIDTH,
                label="Compile log",
                object_field="compile_log",
                render_as=ObjectTextPanel.RenderOptions.CODE,
            ),
            ObjectsTablePanel(
                weight=400,
                section=SectionChoices.FULL_WIDTH,
                table_class=tables.SchemaMemberTable,
                table_filter="schema_set",
                exclude_columns=["schema_set"],
                select_related_fields=["module"],
            ),
        ],
        extra_tabs=[
            DistinctViewTab(
                weight=1000,
                tab_id="upgrade_impact",
                label="Upgrade Impact",
                url_name="plugins:nautobot_golden_config_extension_yang:schemaset_upgrade_impact",
            ),
        ],
    )


class SchemaMemberUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for SchemaMember."""

    queryset = models.SchemaMember.objects.select_related("schema_set", "module")
    filterset_class = filters.SchemaMemberFilterSet
    filterset_form_class = forms.SchemaMemberFilterForm
    serializer_class = serializers.SchemaMemberSerializer
    table_class = tables.SchemaMemberTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )


class TrackedPathUIViewSet(DiscoveredObjectViewSet):  # pylint: disable=too-many-ancestors,abstract-method
    """Views for TrackedPath."""

    queryset = models.TrackedPath.objects.select_related("schema_set")
    filterset_class = filters.TrackedPathFilterSet
    filterset_form_class = forms.TrackedPathFilterForm
    serializer_class = serializers.TrackedPathSerializer
    table_class = tables.TrackedPathTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )


class SchemaBindingUIViewSet(NautobotUIViewSet):  # pylint: disable=too-many-ancestors
    """Views for SchemaBinding."""

    queryset = models.SchemaBinding.objects.select_related("software_version__platform", "device_type", "schema_set")
    bulk_update_form_class = forms.SchemaBindingBulkEditForm
    filterset_class = filters.SchemaBindingFilterSet
    filterset_form_class = forms.SchemaBindingFilterForm
    form_class = forms.SchemaBindingForm
    lookup_field = "pk"
    serializer_class = serializers.SchemaBindingSerializer
    table_class = tables.SchemaBindingTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )


class ModuleAdoptionUIViewSet(NautobotUIViewSet):  # pylint: disable=too-many-ancestors
    """Views for ModuleAdoption."""

    queryset = models.ModuleAdoption.objects.select_related("schema_set", "module", "adopted_by")
    bulk_update_form_class = forms.ModuleAdoptionBulkEditForm
    filterset_class = filters.ModuleAdoptionFilterSet
    filterset_form_class = forms.ModuleAdoptionFilterForm
    form_class = forms.ModuleAdoptionForm
    lookup_field = "pk"
    serializer_class = serializers.ModuleAdoptionSerializer
    table_class = tables.ModuleAdoptionTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )

    def form_save(self, form, **kwargs):
        """Record who changed the status."""
        if "status" in form.changed_data:
            form.instance.adopted_by = self.request.user
        return super().form_save(form, **kwargs)


class YangRuleExtensionUIViewSet(NautobotUIViewSet):  # pylint: disable=too-many-ancestors
    """Views for YangRuleExtension."""

    queryset = models.YangRuleExtension.objects.select_related("compliance_rule__platform", "compliance_rule__feature")
    bulk_update_form_class = forms.YangRuleExtensionBulkEditForm
    filterset_class = filters.YangRuleExtensionFilterSet
    filterset_form_class = forms.YangRuleExtensionFilterForm
    form_class = forms.YangRuleExtensionForm
    lookup_field = "pk"
    serializer_class = serializers.YangRuleExtensionSerializer
    table_class = tables.YangRuleExtensionTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )


class YangPlatformSettingUIViewSet(NautobotUIViewSet):  # pylint: disable=too-many-ancestors
    """Views for YangPlatformSetting."""

    queryset = models.YangPlatformSetting.objects.select_related("platform")
    bulk_update_form_class = forms.YangPlatformSettingBulkEditForm
    filterset_class = filters.YangPlatformSettingFilterSet
    filterset_form_class = forms.YangPlatformSettingFilterForm
    form_class = forms.YangPlatformSettingForm
    lookup_field = "pk"
    serializer_class = serializers.YangPlatformSettingSerializer
    table_class = tables.YangPlatformSettingTable

    object_detail_content = ObjectDetailContent(
        panels=[ObjectFieldsPanel(weight=100, section=SectionChoices.LEFT_HALF, fields="__all__")],
    )


class SoftwareVersionYangView(ObjectView):
    """The YANG tab of a Software Version: bound SchemaSets, module adoption and the path tree (SPEC 6.2)."""

    queryset = SoftwareVersion.objects.all()
    template_name = "nautobot_golden_config_extension_yang/softwareversion_yang.html"

    def get_extra_context(self, request, instance):
        """Bindings, the selected SchemaSet's adoptions, and paths of its adopted modules or a path search."""
        context = super().get_extra_context(request, instance)
        bindings = list(
            models.SchemaBinding.objects.restrict(request.user, "view")
            .filter(software_version=instance)
            .select_related("schema_set", "device_type")
            .order_by("protocol", "device_type")
        )
        selected = next((b.schema_set for b in bindings if str(b.schema_set_id) == request.GET.get("schema_set")), None)
        if selected is None and bindings:
            selected = bindings[0].schema_set
        context.update(
            {
                "active_tab": "yang",
                "object_detail_content": SoftwareVersionUIViewSet.object_detail_content,
                "verbose_name": SoftwareVersion._meta.verbose_name,
                "bindings": bindings,
                "selected": selected,
                "module_search": request.GET.get("q", "").strip(),
                "path_search": request.GET.get("path", "").strip(),
            }
        )
        if selected is None:
            return context

        adoptions = (
            models.ModuleAdoption.objects.restrict(request.user, "view")
            .filter(schema_set=selected)
            .select_related("module", "adopted_by", "schema_set")
        )
        if context["module_search"]:
            adoptions = adoptions.filter(module__name__icontains=context["module_search"])
        table = tables.ModuleAdoptionTable(adoptions, user=request.user, exclude=["schema_set"])
        context["can_change_adoptions"] = request.user.has_perm(
            "nautobot_golden_config_extension_yang.change_moduleadoption"
        )
        if context["can_change_adoptions"]:
            # The selection checkboxes feed the Adopt/Ignore buttons; Nautobot hides this column by default.
            table.columns.show("pk")
        paginate = {"paginator_class": EnhancedPaginator, "per_page": get_paginate_count(request)}
        RequestConfig(request, paginate).configure(table)
        context["adoption_table"] = table
        # Plain values: a template calls a ChoiceSet class, so its attributes would render empty.
        context["adopt_status"] = choices.AdoptionStatusChoices.ADOPTED
        context["ignore_status"] = choices.AdoptionStatusChoices.IGNORED

        adopted = list(
            selected.adoptions.filter(status=choices.AdoptionStatusChoices.ADOPTED).values_list(
                "module__name", flat=True
            )
        )
        context["adopted_modules"] = adopted
        if context["path_search"]:
            index = schema_index(selected)
            matches = sorted(path for path in index if context["path_search"] in path)
            context["path_matches"] = [index[path] for path in matches[:MAX_SEARCH_RESULTS]]
            context["path_match_count"] = len(matches)
        elif adopted:
            index = schema_index(selected)
            paths = {}
            for name in adopted:
                paths.update(schema.module_paths(index, name))
            context["path_tree"] = path_tree(paths)
        context["compare_targets"] = (
            models.SchemaSet.objects.restrict(request.user, "view")
            .filter(protocol=selected.protocol, bindings__software_version__platform=instance.platform)
            .exclude(pk=selected.pk)
            .distinct()
            .prefetch_related("bindings__software_version")
        )
        return context


class ModuleAdoptionStatusView(ObjectPermissionRequiredMixin, View):
    """Set the status of selected module adoptions, recording who set it (bulk adopt and ignore)."""

    queryset = models.ModuleAdoption.objects.all()

    def get_required_permission(self):
        """Changing an adoption's status needs the change permission."""
        return "nautobot_golden_config_extension_yang.change_moduleadoption"

    def post(self, request):
        """Apply `status` to the adoptions in `pk`, then return to `return_url`."""
        status = request.POST.get("status")
        return_url = request.POST.get("return_url", "")
        if not url_has_allowed_host_and_scheme(return_url, allowed_hosts={request.get_host()}):
            return_url = "/"
        if status not in choices.AdoptionStatusChoices.values():
            messages.error(request, "Choose a valid status.")
            return redirect(return_url)
        adoptions = self.queryset.filter(pk__in=request.POST.getlist("pk"))
        with transaction.atomic():
            for adoption in adoptions:
                if adoption.status != status:
                    adoption.status = status
                    adoption.adopted_by = request.user
                    adoption.validated_save()
        messages.success(
            request, f"Set {len(adoptions)} module(s) to {choices.AdoptionStatusChoices.as_dict()[status]}."
        )
        return redirect(return_url)


class SchemaSetUpgradeImpactView(ObjectView):
    """Compare a SchemaSet with another one of the same platform and protocol (upgrade impact report)."""

    queryset = models.SchemaSet.objects.all()
    template_name = "nautobot_golden_config_extension_yang/schemaset_upgrade_impact.html"

    def get_extra_context(self, request, instance):
        """The target choices and, when a target is chosen, the impact report."""
        context = super().get_extra_context(request, instance)
        platforms = instance.bindings.values_list("software_version__platform", flat=True)
        targets = (
            models.SchemaSet.objects.restrict(request.user, "view")
            .filter(protocol=instance.protocol, bindings__software_version__platform__in=platforms)
            .exclude(pk=instance.pk)
            .distinct()
            .prefetch_related("bindings__software_version")
        )
        context.update(
            {
                "active_tab": "upgrade_impact",
                "object_detail_content": SchemaSetUIViewSet.object_detail_content,
                "verbose_name": models.SchemaSet._meta.verbose_name,
                "targets": targets,
            }
        )
        target_pk = request.GET.get("target")
        if target_pk:
            try:
                target_pk = uuid.UUID(target_pk)
            except ValueError as error:
                raise Http404("No such schema set.") from error
            target = get_object_or_404(targets, pk=target_pk)
            binding = instance.bindings.select_related("software_version__platform").first()
            if binding is not None:
                context["impact"] = upgrade_impact(instance, target, binding.software_version.platform.network_driver)
        return context


class DriftAcceptanceUIViewSet(NautobotUIViewSet):  # pylint: disable=too-many-ancestors
    """Views for DriftAcceptance (SH-1)."""

    queryset = models.DriftAcceptance.objects.select_related(*models.DRIFT_ACCEPTANCE_RELATED)
    bulk_update_form_class = forms.DriftAcceptanceBulkEditForm
    filterset_class = filters.DriftAcceptanceFilterSet
    filterset_form_class = forms.DriftAcceptanceFilterForm
    form_class = forms.DriftAcceptanceForm
    lookup_field = "pk"
    serializer_class = serializers.DriftAcceptanceSerializer
    table_class = tables.DriftAcceptanceTable

    def form_save(self, form, **kwargs):
        """Record the requesting user as the one who accepted the drift."""
        if form.instance._state.adding:  # pylint: disable=protected-access
            form.instance.accepted_by = self.request.user
        return super().form_save(form, **kwargs)

    object_detail_content = ObjectDetailContent(
        panels=[
            ObjectFieldsPanel(
                weight=100,
                section=SectionChoices.LEFT_HALF,
                fields=["config_compliance", "accepted_by", "reason", "expires"],
            ),
            ObjectTextPanel(
                weight=200,
                section=SectionChoices.RIGHT_HALF,
                label="Accepted Missing Configuration",
                object_field="accepted_missing",
                render_as=ObjectTextPanel.RenderOptions.JSON,
            ),
            ObjectTextPanel(
                weight=300,
                section=SectionChoices.RIGHT_HALF,
                label="Accepted Extra Configuration",
                object_field="accepted_extra",
                render_as=ObjectTextPanel.RenderOptions.JSON,
            ),
        ],
    )
