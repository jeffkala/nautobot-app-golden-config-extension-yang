"""Views for nautobot_golden_config_extension_yang."""

from nautobot.apps.ui import ObjectDetailContent, ObjectFieldsPanel, ObjectsTablePanel, ObjectTextPanel, SectionChoices
from nautobot.apps.views import (
    NautobotUIViewSet,
    ObjectBulkDestroyViewMixin,
    ObjectChangeLogViewMixin,
    ObjectDestroyViewMixin,
    ObjectDetailViewMixin,
    ObjectListViewMixin,
    ObjectNotesViewMixin,
)

from nautobot_golden_config_extension_yang import filters, forms, models, tables
from nautobot_golden_config_extension_yang.api import serializers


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

    queryset = models.SchemaBinding.objects.select_related("software_version", "device_type", "schema_set")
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

    queryset = models.YangRuleExtension.objects.select_related("compliance_rule")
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
