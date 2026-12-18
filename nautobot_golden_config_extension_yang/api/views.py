"""API views for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import NautobotModelViewSet, ReadOnlyModelViewSet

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


class YangSchemaViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """YangSchema viewset."""

    queryset = models.YangSchema.objects.select_related("software_version", "device_type", "discovered_from")
    serializer_class = serializers.YangSchemaSerializer
    filterset_class = filters.YangSchemaFilterSet
    http_method_names = DISCOVERED_METHODS


class YangPathViewSet(ReadOnlyModelViewSet):  # pylint: disable=too-many-ancestors
    """YangPath viewset: discovery replaces these rows, so the API only reads them."""

    queryset = models.YangPath.objects.select_related("yang_schema__software_version", "yang_schema__device_type")
    serializer_class = serializers.YangPathSerializer
    filterset_class = filters.YangPathFilterSet
