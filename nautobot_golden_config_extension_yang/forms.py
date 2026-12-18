"""Forms for nautobot_golden_config_extension_yang."""

from django import forms
from nautobot.apps.constants import BOOLEAN_WITH_BLANK_CHOICES
from nautobot.apps.forms import (
    BootstrapMixin,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    NautobotFilterForm,
    StaticSelect2,
    StaticSelect2Multiple,
    TagFilterField,
)
from nautobot.dcim.models import Device, DeviceType, Platform, SoftwareVersion
from nautobot_golden_config.models import ComplianceFeature

from nautobot_golden_config_extension_yang import choices, models


class YangModuleFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for YangModule."""

    model = models.YangModule
    field_order = ["q", "name", "revision"]

    q = forms.CharField(required=False, label="Search")
    name = forms.CharField(required=False)
    revision = forms.CharField(required=False)
    tags = TagFilterField(model)


class YangSchemaFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for YangSchema."""

    model = models.YangSchema
    field_order = [
        "q",
        "platform",
        "software_version",
        "device_type",
        "has_device_type",
        "protocol",
        "compile_status",
        "discovered_from",
    ]

    q = forms.CharField(required=False, label="Search")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    software_version = DynamicModelMultipleChoiceField(queryset=SoftwareVersion.objects.all(), required=False)
    device_type = DynamicModelMultipleChoiceField(queryset=DeviceType.objects.all(), required=False)
    has_device_type = forms.NullBooleanField(
        required=False, label="Has a device type", widget=StaticSelect2(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    protocol = forms.MultipleChoiceField(required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple)
    compile_status = forms.MultipleChoiceField(
        required=False, choices=choices.CompileStatusChoices, widget=StaticSelect2Multiple
    )
    discovered_from = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), required=False)
    tags = TagFilterField(model)


class CliPathFinderForm(BootstrapMixin, forms.Form):
    """Find YANG paths for CLI lines on a platform, to build one Golden Config rule (ADR-0049)."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all())
    feature = DynamicModelChoiceField(
        queryset=ComplianceFeature.objects.all(),
        required=False,
        label="Compliance feature",
        help_text="The feature the new rule belongs to. Needed to continue to the rule form.",
    )
    lines = forms.CharField(
        label="CLI lines",
        max_length=4000,
        widget=forms.Textarea(attrs={"rows": 4}),
        help_text="One CLI line or a few keywords per line, for example `set / system ssh-server mgmt timeout 600`.",
    )

    def clean_lines(self) -> list[str]:
        """Return the non-empty lines."""
        lines = [line.strip() for line in self.cleaned_data["lines"].splitlines() if line.strip()]
        if not lines:
            raise forms.ValidationError("Enter at least one CLI line.")
        return lines


class YangPathFilterForm(BootstrapMixin, forms.Form):
    """Filter form for YangPath."""

    model = models.YangPath
    field_order = ["q", "platform", "software_version", "yang_schema", "module", "kind"]

    q = forms.CharField(required=False, label="Search", help_text="Path or description contains.")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    software_version = DynamicModelMultipleChoiceField(queryset=SoftwareVersion.objects.all(), required=False)
    yang_schema = DynamicModelMultipleChoiceField(
        queryset=models.YangSchema.objects.all(), required=False, label="YANG schema"
    )
    module = forms.CharField(required=False)
    kind = forms.CharField(required=False)
