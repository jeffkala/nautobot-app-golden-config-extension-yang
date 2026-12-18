"""API views for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import NautobotModelViewSet, ReadOnlyModelViewSet
from rest_framework.exceptions import MethodNotAllowed

from nautobot_golden_config_extension_yang import filters, models
from nautobot_golden_config_extension_yang.api import serializers


class DiscoveredModelViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """Records discovery writes: the API reads, tags, annotates and deletes them, but does not create them.

    Their serializers make every field but tags and custom fields read-only, so an update changes only those.
    """

    def create(self, request, *args, **kwargs):
        """Refuse: discovery creates these records."""
        raise MethodNotAllowed(request.method, detail="Discovery creates these records.")


class YangModuleViewSet(DiscoveredModelViewSet):  # pylint: disable=too-many-ancestors
    """YangModule viewset."""

    queryset = models.YangModule.objects.all()
    serializer_class = serializers.YangModuleSerializer
    filterset_class = filters.YangModuleFilterSet


class YangSchemaViewSet(DiscoveredModelViewSet):  # pylint: disable=too-many-ancestors
    """YangSchema viewset."""

    queryset = models.YangSchema.objects.select_related("software_version", "device_type", "discovered_from")
    serializer_class = serializers.YangSchemaSerializer
    filterset_class = filters.YangSchemaFilterSet


class YangPathViewSet(ReadOnlyModelViewSet):  # pylint: disable=too-many-ancestors
    """YangPath viewset: discovery replaces these rows, so the API only reads them."""

    queryset = models.YangPath.objects.select_related("yang_schema__software_version", "yang_schema__device_type")
    serializer_class = serializers.YangPathSerializer
    filterset_class = filters.YangPathFilterSet
