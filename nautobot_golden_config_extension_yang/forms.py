"""Forms for nautobot_golden_config_extension_yang."""

from django import forms
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.forms import (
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
from nautobot.dcim.models import DeviceType, Platform, SoftwareVersion
from nautobot_golden_config.models import ComplianceRule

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
    """Bulk adopt or ignore modules."""

    pk = forms.ModelMultipleChoiceField(queryset=models.ModuleAdoption.objects.all(), widget=forms.MultipleHiddenInput)
    status = forms.ChoiceField(
        required=False, choices=add_blank_choice(choices.AdoptionStatusChoices), widget=StaticSelect2
    )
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
