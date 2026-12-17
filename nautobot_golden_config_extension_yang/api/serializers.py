"""API serializers for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import NautobotModelSerializer, TaggedModelSerializerMixin

from nautobot_golden_config_extension_yang import models


class YangModuleSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """YangModule serializer."""

    class Meta:
        """Meta attributes."""

        model = models.YangModule
        fields = "__all__"


class YangSchemaSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """YangSchema serializer."""

    class Meta:
        """Meta attributes."""

        model = models.YangSchema
        fields = "__all__"
