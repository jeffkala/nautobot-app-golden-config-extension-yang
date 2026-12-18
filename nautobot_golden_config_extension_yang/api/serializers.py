"""API serializers for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import (
    BaseModelSerializer,
    NautobotModelSerializer,
    TaggedModelSerializerMixin,
    TreeModelSerializerMixin,
)

from nautobot_golden_config_extension_yang import models


def discovered_fields(model) -> list[str]:
    """Return the fields of `model` that discovery writes: all of them but tags and custom fields."""
    return [
        field.name
        for field in model._meta.get_fields()
        if field.concrete and field.name not in ("tags", "_custom_field_data")
    ]


class YangModuleSerializer(TaggedModelSerializerMixin, NautobotModelSerializer):  # pylint: disable=too-many-ancestors
    """YangModule serializer; only tags and custom fields can be changed."""

    class Meta:
        """Meta attributes."""

        model = models.YangModule
        fields = "__all__"
        read_only_fields = discovered_fields(models.YangModule)


class YangSchemaSerializer(TaggedModelSerializerMixin, NautobotModelSerializer):  # pylint: disable=too-many-ancestors
    """YangSchema serializer; only tags and custom fields can be changed."""

    class Meta:
        """Meta attributes."""

        model = models.YangSchema
        fields = "__all__"
        read_only_fields = discovered_fields(models.YangSchema)


class YangPathSerializer(TreeModelSerializerMixin, BaseModelSerializer):  # pylint: disable=too-many-ancestors
    """YangPath serializer: read-only rows that discovery writes."""

    class Meta:
        """Meta attributes."""

        model = models.YangPath
        fields = "__all__"
