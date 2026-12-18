"""API serializers for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import BaseModelSerializer, NautobotModelSerializer, TaggedModelSerializerMixin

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


class YangPathSerializer(BaseModelSerializer):  # pylint: disable=too-many-ancestors
    """YangPath serializer: read-only rows that discovery writes."""

    class Meta:
        """Meta attributes."""

        model = models.YangPath
        fields = "__all__"
