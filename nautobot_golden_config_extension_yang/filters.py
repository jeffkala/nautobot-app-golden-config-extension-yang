"""Filtering for nautobot_golden_config_extension_yang."""

import django_filters
from nautobot.apps.filters import (
    BaseFilterSet,
    NaturalKeyOrPKMultipleChoiceFilter,
    NautobotFilterSet,
    RelatedMembershipBooleanFilter,
    SearchFilter,
)
from nautobot.dcim.models import Platform, SoftwareVersion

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


class YangPathFilterSet(BaseFilterSet):
    """Filter for YangPath."""

    q = SearchFilter(filter_predicates={"path": "icontains", "description": "icontains"})
    software_version = django_filters.ModelMultipleChoiceFilter(
        field_name="yang_schema__software_version",
        queryset=SoftwareVersion.objects.all(),
        label="Software version (ID)",
    )
    platform = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="yang_schema__software_version__platform",
        queryset=Platform.objects.all(),
        to_field_name="name",
        label="Platform (name or ID)",
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.YangPath
        fields = "__all__"
