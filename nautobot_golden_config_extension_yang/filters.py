"""Filtering for nautobot_golden_config_extension_yang."""

import django_filters
from django.db.models import Q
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
    parent = django_filters.ModelMultipleChoiceFilter(queryset=models.YangPath.objects.all(), label="Parent path (ID)")
    subtree = django_filters.ModelMultipleChoiceFilter(
        queryset=models.YangPath.objects.all(),
        method="filter_subtree",
        label="Paths and everything below them (ID)",
    )
    max_depth = django_filters.NumberFilter(
        method="filter_max_depth",
        label="Maximum depth (1 is top-level paths only)",
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.YangPath
        fields = "__all__"

    def filter_subtree(self, queryset, name, value):  # pylint: disable=unused-argument
        """Paths that are, or are below, one of the given paths, in the same schema."""
        if not value:
            return queryset
        query = Q(pk__in=[])
        for node in value:
            query |= Q(yang_schema=node.yang_schema_id) & (Q(path=node.path) | Q(path__startswith=f"{node.path}/"))
        return queryset.filter(query)

    def filter_max_depth(self, queryset, name, value):  # pylint: disable=unused-argument
        """Paths at most `value` levels deep, as Nautobot's location filter counts them."""
        if value is None or value < 1:
            return queryset
        return queryset.exclude(**{f"{'parent__' * int(value)}isnull": False})
