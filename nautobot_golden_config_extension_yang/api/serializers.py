"""API serializers for nautobot_golden_config_extension_yang."""

from nautobot.apps.api import NautobotModelSerializer, TaggedModelSerializerMixin
from rest_framework import serializers

from nautobot_golden_config_extension_yang import models


class YangModuleSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """YangModule serializer."""

    class Meta:
        """Meta attributes."""

        model = models.YangModule
        fields = "__all__"


class SchemaSetSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """SchemaSet serializer."""

    class Meta:
        """Meta attributes."""

        model = models.SchemaSet
        fields = "__all__"


class SchemaMemberSerializer(NautobotModelSerializer):  # pylint: disable=too-many-ancestors
    """SchemaMember serializer."""

    class Meta:
        """Meta attributes."""

        model = models.SchemaMember
        fields = "__all__"


class SchemaBindingSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """SchemaBinding serializer."""

    class Meta:
        """Meta attributes."""

        model = models.SchemaBinding
        fields = "__all__"
        # Uniqueness with a nullable device_type is enforced in SchemaBinding.clean().
        validators = []


class ModuleAdoptionSerializer(NautobotModelSerializer):  # pylint: disable=too-many-ancestors
    """ModuleAdoption serializer."""

    class Meta:
        """Meta attributes."""

        model = models.ModuleAdoption
        fields = "__all__"

    def create(self, validated_data):
        """Record the requesting user as the one who set the status."""
        return super().create({**validated_data, "adopted_by": self.context["request"].user})

    def update(self, instance, validated_data):
        """Record the requesting user when the status changes."""
        if validated_data.get("status", instance.status) != instance.status:
            validated_data = {**validated_data, "adopted_by": self.context["request"].user}
        return super().update(instance, validated_data)


class TrackedPathSerializer(NautobotModelSerializer):  # pylint: disable=too-many-ancestors
    """TrackedPath serializer."""

    class Meta:
        """Meta attributes."""

        model = models.TrackedPath
        fields = "__all__"


class YangRuleExtensionSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """YangRuleExtension serializer."""

    class Meta:
        """Meta attributes."""

        model = models.YangRuleExtension
        fields = "__all__"

    def validate_ignore_paths(self, value):
        """Require a list of paths; drop empty entries, which CSV import produces for an empty list."""
        if not isinstance(value, list) or not all(isinstance(path, str) for path in value):
            raise serializers.ValidationError("Expected a list of path strings.")
        return [path for path in value if path]


class YangPlatformSettingSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting serializer."""

    class Meta:
        """Meta attributes."""

        model = models.YangPlatformSetting
        fields = "__all__"


class DriftAcceptanceSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """DriftAcceptance serializer; `status` says whether it still covers the current result."""

    status = serializers.CharField(read_only=True)

    class Meta:
        """Meta attributes."""

        model = models.DriftAcceptance
        fields = "__all__"

    def create(self, validated_data):
        """Record the requesting user as the one who accepted the drift."""
        return super().create({**validated_data, "accepted_by": self.context["request"].user})
