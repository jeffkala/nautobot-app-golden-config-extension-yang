"""Tables for nautobot_golden_config_extension_yang."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, ChoiceFieldColumn, TagColumn, ToggleColumn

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
        fields = ("pk", "name", "revision", "sha256", "actions")
        default_columns = ("pk", "name", "revision", "actions")


class YangSchemaTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangSchema."""

    pk = ToggleColumn()
    # The schema is named by its software version (and device type), and links to the schema itself.
    software_version = tables.Column(
        linkify=lambda record: record.get_absolute_url(),
        verbose_name="Schema",
        order_by=("software_version__platform__name", "software_version__version", "device_type__model"),
    )
    platform = tables.Column(accessor="software_version__platform", linkify=True)
    device_type = tables.Column(linkify=True)
    discovered_from = tables.Column(linkify=True)
    protocol = ChoiceFieldColumn()
    compile_status = ChoiceFieldColumn()
    modules = tables.Column(verbose_name="Modules", orderable=False)
    path_count = tables.Column(verbose_name="Config Paths")
    tags = TagColumn(url_name="plugins:nautobot_golden_config_extension_yang:yangschema_list")
    actions = ButtonsColumn(models.YangSchema, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangSchema
        fields = (
            "pk",
            "software_version",
            "platform",
            "device_type",
            "protocol",
            "protocols",
            "modules",
            "path_count",
            "compile_status",
            "discovered_at",
            "discovered_from",
            "tags",
            "actions",
        )
        default_columns = (
            "pk",
            "software_version",
            "platform",
            "device_type",
            "protocol",
            "modules",
            "path_count",
            "compile_status",
            "discovered_at",
            "actions",
        )

    def render_software_version(self, record):
        """Name the schema by its software version (and device type)."""
        return str(record)

    def render_protocols(self, value):
        """List the protocols that answered."""
        return ", ".join(value) or "—"

    def render_modules(self, value):
        """Count the modules the device advertises; submodules and other sources it does not advertise are left out."""
        return sum(1 for entry in value if "features" in entry)


class YangPathTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangPath."""

    yang_schema = tables.Column(linkify=True, verbose_name="Schema")
    path = tables.TemplateColumn(template_code='<a href="{{ record.get_absolute_url }}"><code>{{ value }}</code></a>')
    description = tables.Column(attrs={"td": {"class": "text-wrap"}})

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangPath
        fields = ("path", "kind", "type", "module", "description", "yang_schema")
        default_columns = ("path", "kind", "type", "module", "yang_schema")
