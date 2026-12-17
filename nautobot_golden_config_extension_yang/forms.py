"""Forms for nautobot_golden_config_extension_yang."""

from django import forms
from nautobot.apps.constants import BOOLEAN_WITH_BLANK_CHOICES, CHARFIELD_MAX_LENGTH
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
    """Find YANG paths for a CLI line or keywords on a platform."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all())
    q = forms.CharField(
        label="CLI line or keywords",
        max_length=CHARFIELD_MAX_LENGTH,
        help_text="For example `set / system ntp server 192.0.2.1` or `ntp server`.",
    )
