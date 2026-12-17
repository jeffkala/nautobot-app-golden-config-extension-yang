"""Forms for nautobot_golden_config_extension_yang."""

from django import forms
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils.text import slugify
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.forms import (
    BootstrapMixin,
    DatePicker,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    NautobotBulkEditForm,
    NautobotFilterForm,
    NautobotModelForm,
    StaticSelect2,
    StaticSelect2Multiple,
    TagFilterField,
    TagsBulkEditFormMixin,
    add_blank_choice,
)
from nautobot.dcim.models import Device, DeviceType, Platform, SoftwareVersion
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, ConfigCompliance

from nautobot_golden_config_extension_yang import choices, models


class YangModuleFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for YangModule."""

    model = models.YangModule
    field_order = ["q", "name", "revision", "origin"]

    q = forms.CharField(required=False, label="Search")
    name = forms.CharField(required=False)
    revision = forms.CharField(required=False)
    origin = forms.MultipleChoiceField(
        required=False, choices=choices.ModuleOriginChoices, widget=StaticSelect2Multiple
    )
    tags = TagFilterField(model)


class SchemaSetFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for SchemaSet."""

    model = models.SchemaSet
    field_order = ["q", "protocol", "compile_status"]

    q = forms.CharField(required=False, label="Search")
    protocol = forms.MultipleChoiceField(required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple)
    compile_status = forms.MultipleChoiceField(
        required=False, choices=choices.CompileStatusChoices, widget=StaticSelect2Multiple
    )
    tags = TagFilterField(model)


class SchemaMemberFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for SchemaMember."""

    model = models.SchemaMember
    field_order = ["q", "schema_set", "in_scope", "is_import_only"]

    q = forms.CharField(required=False, label="Search")
    schema_set = DynamicModelMultipleChoiceField(queryset=models.SchemaSet.objects.all(), required=False)
    in_scope = forms.NullBooleanField(
        required=False, widget=StaticSelect2(choices=(("", "---------"), ("True", "Yes"), ("False", "No")))
    )
    is_import_only = forms.NullBooleanField(
        required=False, widget=StaticSelect2(choices=(("", "---------"), ("True", "Yes"), ("False", "No")))
    )


class SchemaBindingForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """SchemaBinding create/edit form."""

    software_version = DynamicModelChoiceField(queryset=SoftwareVersion.objects.all())
    device_type = DynamicModelChoiceField(queryset=DeviceType.objects.all(), required=False)
    schema_set = DynamicModelChoiceField(queryset=models.SchemaSet.objects.all())

    class Meta:
        """Meta attributes."""

        model = models.SchemaBinding
        fields = "__all__"


class SchemaBindingBulkEditForm(TagsBulkEditFormMixin, NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """SchemaBinding bulk edit form."""

    pk = forms.ModelMultipleChoiceField(queryset=models.SchemaBinding.objects.all(), widget=forms.MultipleHiddenInput)
    schema_set = DynamicModelChoiceField(queryset=models.SchemaSet.objects.all(), required=False)

    class Meta:
        """Meta attributes."""

        nullable_fields = []


class SchemaBindingFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for SchemaBinding."""

    model = models.SchemaBinding
    field_order = ["q", "platform", "software_version", "protocol", "schema_set"]

    q = forms.CharField(required=False, label="Search")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    software_version = DynamicModelMultipleChoiceField(queryset=SoftwareVersion.objects.all(), required=False)
    protocol = forms.MultipleChoiceField(required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple)
    schema_set = DynamicModelMultipleChoiceField(queryset=models.SchemaSet.objects.all(), required=False)
    tags = TagFilterField(model)


class ModuleAdoptionForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """ModuleAdoption create/edit form."""

    schema_set = DynamicModelChoiceField(queryset=models.SchemaSet.objects.all())
    module = DynamicModelChoiceField(queryset=models.YangModule.objects.all())

    class Meta:
        """Meta attributes."""

        model = models.ModuleAdoption
        fields = "__all__"


class ModuleAdoptionBulkEditForm(NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """Bulk edit module adoption notes."""

    # Status changes go through the Adopt/Ignore actions, which record who made them; bulk edit cannot.
    pk = forms.ModelMultipleChoiceField(queryset=models.ModuleAdoption.objects.all(), widget=forms.MultipleHiddenInput)
    note = forms.CharField(required=False, max_length=CHARFIELD_MAX_LENGTH)

    class Meta:
        """Meta attributes."""

        nullable_fields = ["note"]


class ModuleAdoptionFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for ModuleAdoption."""

    model = models.ModuleAdoption
    field_order = ["q", "schema_set", "status"]

    q = forms.CharField(required=False, label="Search")
    schema_set = DynamicModelMultipleChoiceField(queryset=models.SchemaSet.objects.all(), required=False)
    status = forms.MultipleChoiceField(
        required=False, choices=choices.AdoptionStatusChoices, widget=StaticSelect2Multiple
    )


class TrackedPathFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for TrackedPath."""

    model = models.TrackedPath
    field_order = ["q", "schema_set", "status", "node_kind"]

    q = forms.CharField(required=False, label="Search")
    schema_set = DynamicModelMultipleChoiceField(queryset=models.SchemaSet.objects.all(), required=False)
    status = forms.MultipleChoiceField(
        required=False, choices=choices.TrackedPathStatusChoices, widget=StaticSelect2Multiple
    )
    node_kind = forms.MultipleChoiceField(required=False, choices=choices.NodeKindChoices, widget=StaticSelect2Multiple)


class YangRuleExtensionForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """YangRuleExtension create/edit form."""

    compliance_rule = DynamicModelChoiceField(queryset=ComplianceRule.objects.all())

    class Meta:
        """Meta attributes."""

        model = models.YangRuleExtension
        fields = "__all__"


class YangRuleExtensionBulkEditForm(TagsBulkEditFormMixin, NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """YangRuleExtension bulk edit form."""

    pk = forms.ModelMultipleChoiceField(
        queryset=models.YangRuleExtension.objects.all(), widget=forms.MultipleHiddenInput
    )
    protocol = forms.ChoiceField(
        required=False, choices=add_blank_choice(choices.ProtocolChoices), widget=StaticSelect2
    )

    class Meta:
        """Meta attributes."""

        nullable_fields = ["protocol"]


class YangRuleExtensionFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for YangRuleExtension."""

    model = models.YangRuleExtension
    field_order = ["q", "platform", "protocol"]

    q = forms.CharField(required=False, label="Search")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    protocol = forms.MultipleChoiceField(required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple)
    tags = TagFilterField(model)


class YangPlatformSettingForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting create/edit form."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all())

    class Meta:
        """Meta attributes."""

        model = models.YangPlatformSetting
        fields = "__all__"


class YangPlatformSettingBulkEditForm(TagsBulkEditFormMixin, NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting bulk edit form."""

    pk = forms.ModelMultipleChoiceField(
        queryset=models.YangPlatformSetting.objects.all(), widget=forms.MultipleHiddenInput
    )
    default_protocol = forms.ChoiceField(
        required=False, choices=add_blank_choice(choices.ProtocolChoices), widget=StaticSelect2
    )

    class Meta:
        """Meta attributes."""

        nullable_fields = []


class YangPlatformSettingFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for YangPlatformSetting."""

    model = models.YangPlatformSetting
    field_order = ["q", "platform", "default_protocol", "overridden"]

    q = forms.CharField(required=False, label="Search")
    platform = DynamicModelMultipleChoiceField(queryset=Platform.objects.all(), to_field_name="name", required=False)
    default_protocol = forms.MultipleChoiceField(
        required=False, choices=choices.ProtocolChoices, widget=StaticSelect2Multiple
    )
    overridden = forms.NullBooleanField(
        required=False, widget=StaticSelect2(choices=(("", "---------"), ("True", "Yes"), ("False", "No")))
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


class ControlCoverageForm(BootstrapMixin, forms.Form):
    """Choose the platform of the control coverage report."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all(), required=False)


class YangRuleCreateForm(BootstrapMixin, forms.Form):
    """Create a Golden Config `yang` rule and its YANG settings from a path (SPEC 6.4, MH-2, MH-6)."""

    platform = DynamicModelChoiceField(queryset=Platform.objects.all())
    feature = DynamicModelChoiceField(
        queryset=ComplianceFeature.objects.all(),
        required=False,
        help_text="An existing Golden Config feature. Golden Config allows one rule per feature and platform.",
    )
    new_feature = forms.CharField(
        label="Or a new feature",
        required=False,
        max_length=CHARFIELD_MAX_LENGTH,
        help_text="Name of a feature to create, such as `ntp`.",
    )
    path = forms.CharField(
        max_length=models.PATH_MAX_LENGTH,
        help_text="Type a CLI keyword or part of a path and pick a suggestion, for example `ntp server`.",
        widget=forms.TextInput(attrs={"list": "yang-path-suggestions", "autocomplete": "off"}),
    )
    description = forms.CharField(required=False, max_length=CHARFIELD_MAX_LENGTH)
    allow_unverified = forms.BooleanField(
        required=False,
        label="Allow an unverified path",
        help_text="Create the rule even though no verification probe found data at the path (MH-6).",
    )

    def __init__(self, *args, user=None, **kwargs):
        """Offer only the platforms and features `user` can view."""
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["platform"].queryset = Platform.objects.restrict(user, "view")
            self.fields["feature"].queryset = ComplianceFeature.objects.restrict(user, "view")

    def clean(self):
        """Exactly one of feature and new feature; the feature has no rule on the platform yet."""
        cleaned = super().clean()
        feature, new_feature, platform = cleaned.get("feature"), cleaned.get("new_feature"), cleaned.get("platform")
        if bool(feature) == bool(new_feature):
            raise forms.ValidationError("Choose an existing feature or name a new one.")
        # Golden Config features are unique by name and by slug; the slug is made from the name.
        if (
            new_feature
            and ComplianceFeature.objects.filter(Q(name=new_feature) | Q(slug=slugify(new_feature))).exists()
        ):
            self.add_error("new_feature", f"Feature `{new_feature}` exists; choose it above.")
        if feature and platform and ComplianceRule.objects.filter(feature=feature, platform=platform).exists():
            self.add_error("feature", f"`{feature}` already has a rule on {platform}.")
        return cleaned


class DriftAcceptanceForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """Accept a non-compliant result as a documented exception (SH-1)."""

    config_compliance = DynamicModelChoiceField(
        queryset=ConfigCompliance.objects.filter(compliance=False),
        label="Compliance result",
        query_params={"compliance": False},
    )

    class Meta:
        """Meta attributes."""

        model = models.DriftAcceptance
        fields = "__all__"
        widgets = {"expires": DatePicker()}

    def __init__(self, *args, **kwargs):
        """On edit, show the accepted result read-only: the acceptance stays on it, even once it is compliant."""
        super().__init__(*args, **kwargs)
        if self.instance.present_in_database:
            field = self.fields["config_compliance"]
            field.queryset = ConfigCompliance.objects.filter(pk=self.instance.config_compliance_id)
            field.disabled = True


class DriftAcceptanceBulkEditForm(TagsBulkEditFormMixin, NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """DriftAcceptance bulk edit form: extend or shorten several acceptances at once."""

    pk = forms.ModelMultipleChoiceField(queryset=models.DriftAcceptance.objects.all(), widget=forms.MultipleHiddenInput)
    expires = forms.DateField(required=False, widget=DatePicker())

    class Meta:
        """Meta attributes."""

        nullable_fields = []


class DriftAcceptanceFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for DriftAcceptance."""

    model = models.DriftAcceptance
    field_order = ["q", "device", "accepted_by"]

    q = forms.CharField(required=False, label="Search")
    device = DynamicModelMultipleChoiceField(queryset=Device.objects.all(), to_field_name="name", required=False)
    accepted_by = DynamicModelMultipleChoiceField(
        queryset=get_user_model().objects.all(), to_field_name="username", required=False
    )
    tags = TagFilterField(model)
