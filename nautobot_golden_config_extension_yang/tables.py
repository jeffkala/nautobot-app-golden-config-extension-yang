"""Tables for nautobot_golden_config_extension_yang."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, BooleanColumn, ButtonsColumn, ToggleColumn

from nautobot_golden_config_extension_yang import models


class YangModuleTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangModule."""

    pk = ToggleColumn()
    name = tables.Column(linkify=True)
    actions = ButtonsColumn(models.YangModule, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangModule
        fields = ("pk", "name", "revision", "namespace", "organization", "origin", "sha256", "actions")
        default_columns = ("pk", "name", "revision", "namespace", "origin", "actions")


class SchemaSetTable(BaseTable):
    # pylint: disable=R0903
    """Table for SchemaSet."""

    pk = ToggleColumn()
    fingerprint = tables.Column(linkify=True, verbose_name="Schema set", accessor="pk", order_by="fingerprint")
    discovered_from = tables.Column(linkify=True)
    actions = ButtonsColumn(models.SchemaSet, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.SchemaSet
        fields = ("pk", "fingerprint", "protocol", "compile_status", "discovered_at", "discovered_from", "actions")

    def render_fingerprint(self, record):
        """Show the protocol and short fingerprint."""
        return str(record)


class SchemaMemberTable(BaseTable):
    # pylint: disable=R0903
    """Table for SchemaMember."""

    pk = ToggleColumn()
    module = tables.Column(linkify=True)
    schema_set = tables.Column(linkify=True)
    in_scope = BooleanColumn()
    is_import_only = BooleanColumn()
    actions = ButtonsColumn(models.SchemaMember, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.SchemaMember
        fields = ("pk", "module", "schema_set", "features", "deviations", "is_import_only", "in_scope", "actions")
        default_columns = ("pk", "module", "features", "deviations", "is_import_only", "in_scope", "actions")


class SchemaBindingTable(BaseTable):
    # pylint: disable=R0903
    """Table for SchemaBinding."""

    pk = ToggleColumn()
    software_version = tables.Column(linkify=True)
    protocol = tables.Column(linkify=True)
    device_type = tables.Column(linkify=True)
    schema_set = tables.Column(linkify=True)
    actions = ButtonsColumn(models.SchemaBinding)

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.SchemaBinding
        fields = ("pk", "software_version", "protocol", "device_type", "schema_set", "actions")


class ModuleAdoptionTable(BaseTable):
    # pylint: disable=R0903
    """Table for ModuleAdoption."""

    pk = ToggleColumn()
    module = tables.Column(linkify=True)
    schema_set = tables.Column(linkify=True)
    status = tables.Column(linkify=True)
    adopted_by = tables.Column()
    actions = ButtonsColumn(models.ModuleAdoption)

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.ModuleAdoption
        fields = ("pk", "module", "schema_set", "status", "adopted_by", "adopted_at", "note", "actions")
        default_columns = ("pk", "module", "status", "adopted_by", "adopted_at", "note", "actions")


class TrackedPathTable(BaseTable):
    # pylint: disable=R0903
    """Table for TrackedPath."""

    pk = ToggleColumn()
    canonical_path = tables.Column(linkify=True)
    schema_set = tables.Column(linkify=True)
    config = BooleanColumn()
    actions = ButtonsColumn(models.TrackedPath, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.TrackedPath
        fields = (
            "pk",
            "canonical_path",
            "schema_set",
            "node_kind",
            "config",
            "leaf_type",
            "status",
            "last_checked",
            "detail",
            "actions",
        )
        default_columns = ("pk", "canonical_path", "node_kind", "leaf_type", "status", "last_checked", "actions")


class YangRuleExtensionTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangRuleExtension."""

    pk = ToggleColumn()
    compliance_rule = tables.Column(linkify=True)
    canonical_path = tables.Column(linkify=True)
    actions = ButtonsColumn(models.YangRuleExtension)

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangRuleExtension
        fields = ("pk", "compliance_rule", "canonical_path", "protocol", "gnmi_origin", "actions")


class YangPlatformSettingTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangPlatformSetting."""

    pk = ToggleColumn()
    platform = tables.Column(linkify=True)
    default_protocol = tables.Column(linkify=True)
    overridden = BooleanColumn()
    actions = ButtonsColumn(models.YangPlatformSetting)

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangPlatformSetting
        fields = ("pk", "platform", "default_protocol", "overridden", "actions")


class DriftAcceptanceTable(BaseTable):
    # pylint: disable=R0903
    """Table for DriftAcceptance."""

    pk = ToggleColumn()
    config_compliance = tables.Column(linkify=True, verbose_name="Compliance result")
    device = tables.Column(accessor="config_compliance__device", linkify=True, orderable=False)
    feature = tables.Column(accessor="config_compliance__rule__feature", orderable=False)
    accepted_by = tables.Column()
    expires = tables.DateColumn(linkify=True)
    status = tables.TemplateColumn(
        template_name="nautobot_golden_config_extension_yang/inc/drift_status.html", orderable=False
    )
    actions = ButtonsColumn(models.DriftAcceptance)

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.DriftAcceptance
        fields = ("pk", "config_compliance", "device", "feature", "accepted_by", "expires", "status", "actions")
