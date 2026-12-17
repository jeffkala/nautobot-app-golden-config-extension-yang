"""API views for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import NautobotModelViewSet

from nautobot_golden_config_extension_yang import filters, models
from nautobot_golden_config_extension_yang.api import serializers

# Discovery owns these records; the API reads and deletes them but does not create or edit them.
DISCOVERED_METHODS = ["get", "delete", "head", "options"]


class YangModuleViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """YangModule viewset."""

    queryset = models.YangModule.objects.all()
    serializer_class = serializers.YangModuleSerializer
    filterset_class = filters.YangModuleFilterSet
    http_method_names = DISCOVERED_METHODS


class SchemaSetViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """SchemaSet viewset."""

    queryset = models.SchemaSet.objects.select_related("discovered_from")
    serializer_class = serializers.SchemaSetSerializer
    filterset_class = filters.SchemaSetFilterSet
    http_method_names = DISCOVERED_METHODS


class SchemaMemberViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """SchemaMember viewset."""

    queryset = models.SchemaMember.objects.select_related("schema_set", "module")
    serializer_class = serializers.SchemaMemberSerializer
    filterset_class = filters.SchemaMemberFilterSet
    http_method_names = DISCOVERED_METHODS


class TrackedPathViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """TrackedPath viewset."""

    queryset = models.TrackedPath.objects.select_related("schema_set")
    serializer_class = serializers.TrackedPathSerializer
    filterset_class = filters.TrackedPathFilterSet
    http_method_names = DISCOVERED_METHODS


class SchemaBindingViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """SchemaBinding viewset."""

    queryset = models.SchemaBinding.objects.select_related("software_version", "device_type", "schema_set")
    serializer_class = serializers.SchemaBindingSerializer
    filterset_class = filters.SchemaBindingFilterSet


class ModuleAdoptionViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """ModuleAdoption viewset."""

    queryset = models.ModuleAdoption.objects.select_related("schema_set", "module", "adopted_by")
    serializer_class = serializers.ModuleAdoptionSerializer
    filterset_class = filters.ModuleAdoptionFilterSet

    def perform_create(self, serializer):
        """Record who set the status."""
        serializer.save(adopted_by=self.request.user)

    def perform_update(self, serializer):
        """Record who changed the status."""
        if serializer.validated_data.get("status", serializer.instance.status) != serializer.instance.status:
            serializer.save(adopted_by=self.request.user)
        else:
            serializer.save()


class YangRuleExtensionViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """YangRuleExtension viewset."""

    queryset = models.YangRuleExtension.objects.select_related("compliance_rule")
    serializer_class = serializers.YangRuleExtensionSerializer
    filterset_class = filters.YangRuleExtensionFilterSet


class YangPlatformSettingViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting viewset."""

    queryset = models.YangPlatformSetting.objects.select_related("platform")
    serializer_class = serializers.YangPlatformSettingSerializer
    filterset_class = filters.YangPlatformSettingFilterSet


class DriftAcceptanceViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """DriftAcceptance viewset."""

    queryset = models.DriftAcceptance.objects.select_related(
        "config_compliance__device", "config_compliance__rule__feature", "accepted_by"
    )
    serializer_class = serializers.DriftAcceptanceSerializer
    filterset_class = filters.DriftAcceptanceFilterSet
