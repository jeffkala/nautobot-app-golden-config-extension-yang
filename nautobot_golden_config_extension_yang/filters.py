"""Filtering for nautobot_golden_config_extension_yang."""

from django.contrib.auth import get_user_model
from nautobot.apps.filters import NaturalKeyOrPKMultipleChoiceFilter, NautobotFilterSet, SearchFilter
from nautobot.dcim.models import Device, Platform

from nautobot_golden_config_extension_yang import models


class YangModuleFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for YangModule."""

    q = SearchFilter(filter_predicates={"name": "icontains", "namespace": "icontains", "revision": "icontains"})

    class Meta:
        """Meta attributes for filter."""

        model = models.YangModule
        fields = "__all__"


class SchemaSetFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for SchemaSet."""

    q = SearchFilter(filter_predicates={"fingerprint": "istartswith"})

    class Meta:
        """Meta attributes for filter."""

        model = models.SchemaSet
        fields = "__all__"


class SchemaMemberFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for SchemaMember."""

    q = SearchFilter(filter_predicates={"module__name": "icontains"})

    class Meta:
        """Meta attributes for filter."""

        model = models.SchemaMember
        fields = "__all__"


class SchemaBindingFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for SchemaBinding."""

    q = SearchFilter(filter_predicates={"software_version__version": "icontains"})
    platform = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="software_version__platform", queryset=Platform.objects.all(), to_field_name="name", label="Platform"
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.SchemaBinding
        fields = "__all__"


class ModuleAdoptionFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for ModuleAdoption."""

    q = SearchFilter(filter_predicates={"module__name": "icontains", "note": "icontains"})
    adopted_by = NaturalKeyOrPKMultipleChoiceFilter(
        queryset=get_user_model().objects.all(), to_field_name="username", label="Adopted by"
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.ModuleAdoption
        fields = "__all__"


class TrackedPathFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for TrackedPath."""

    q = SearchFilter(filter_predicates={"canonical_path": "icontains"})

    class Meta:
        """Meta attributes for filter."""

        model = models.TrackedPath
        fields = "__all__"


class YangRuleExtensionFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for YangRuleExtension."""

    q = SearchFilter(filter_predicates={"canonical_path": "icontains", "compliance_rule__feature__name": "icontains"})
    platform = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="compliance_rule__platform", queryset=Platform.objects.all(), to_field_name="name", label="Platform"
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.YangRuleExtension
        fields = "__all__"


class YangPlatformSettingFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for YangPlatformSetting."""

    q = SearchFilter(filter_predicates={"platform__name": "icontains"})
    platform = NaturalKeyOrPKMultipleChoiceFilter(
        queryset=Platform.objects.all(), to_field_name="name", label="Platform"
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.YangPlatformSetting
        fields = "__all__"


class DriftAcceptanceFilterSet(NautobotFilterSet):  # pylint: disable=too-many-ancestors
    """Filter for DriftAcceptance."""

    q = SearchFilter(
        filter_predicates={
            "reason": "icontains",
            "config_compliance__device__name": "icontains",
            "config_compliance__rule__feature__name": "icontains",
        }
    )
    device = NaturalKeyOrPKMultipleChoiceFilter(
        field_name="config_compliance__device", queryset=Device.objects.all(), to_field_name="name", label="Device"
    )
    accepted_by = NaturalKeyOrPKMultipleChoiceFilter(
        queryset=get_user_model().objects.all(), to_field_name="username", label="Accepted by"
    )

    class Meta:
        """Meta attributes for filter."""

        model = models.DriftAcceptance
        fields = "__all__"
