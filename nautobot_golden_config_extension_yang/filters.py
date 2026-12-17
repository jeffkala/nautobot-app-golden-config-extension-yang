"""Filtering for nautobot_golden_config_extension_yang."""

from nautobot.apps.filters import (
    NaturalKeyOrPKMultipleChoiceFilter,
    NautobotFilterSet,
    RelatedMembershipBooleanFilter,
    SearchFilter,
)
from nautobot.dcim.models import Platform

from nautobot_golden_config_extension_yang import models


class YangModuleFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for YangModule."""

    q = SearchFilter(filter_predicates={"name": "icontains", "revision": "icontains"})

    class Meta:
        """Meta attributes for filter."""

        model = models.YangModule
        fields = "__all__"


class YangSchemaFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for YangSchema."""

    q = SearchFilter(
        filter_predicates={
            "software_version__version": "icontains",
            "software_version__platform__name": "icontains",
            "device_type__model": "icontains",
        }
    )
    platform = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="software_version__platform",
        queryset=Platform.objects.all(),
        to_field_name="name",
        label="Platform (name or ID)",
    )
    has_device_type = RelatedMembershipBooleanFilter(field_name="device_type", label="Has a device type")

    class Meta:
        """Meta attributes for filter."""

        model = models.YangSchema
        fields = "__all__"
