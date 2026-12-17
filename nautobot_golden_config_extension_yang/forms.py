"""Forms for nautobot_golden_config_extension_yang."""

from django import forms
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.forms import (
    BootstrapMixin,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    NautobotFilterForm,
    StaticSelect2Multiple,
    TagFilterField,
)
from nautobot.dcim.models import DeviceType, Platform, SoftwareVersion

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
    field_order = ["q", "platform", "software_version", "device_type", "protocol", "compile_status"]

    q = forms.CharField(required=False, label="Search")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    software_version = DynamicModelMultipleChoiceField(queryset=SoftwareVersion.objects.all(), required=False)
    device_type = DynamicModelMultipleChoiceField(queryset=DeviceType.objects.all(), required=False)
    protocol = forms.MultipleChoiceField(required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple)
    compile_status = forms.MultipleChoiceField(
        required=False, choices=choices.CompileStatusChoices, widget=StaticSelect2Multiple
    )
    tags = TagFilterField(model)


class CliPathFinderForm(BootstrapMixin, forms.Form):
    """Find YANG paths for a CLI line or keywords on a platform (MH-4)."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all())
    q = forms.CharField(
        label="CLI line or keywords",
        max_length=CHARFIELD_MAX_LENGTH,
        help_text="For example `set / system ntp server 192.0.2.1` or `ntp server`.",
    )
