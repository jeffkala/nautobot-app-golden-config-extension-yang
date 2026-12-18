"""Tables for nautobot_golden_config_extension_yang."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, TagColumn, ToggleColumn

from nautobot_golden_config_extension_yang import models


# Rows are the schema's module inventory entries, not `YangModule` objects; `Meta.model` is set because
# `ObjectsTablePanel` reads it, so the name follows what the table lists.
class YangSchemaModuleTable(BaseTable):  # pylint: disable=nb-sub-class-name
    # pylint: disable=R0903
    """The module inventory of one schema: rows are entries of `YangSchema.modules`, not `YangModule` records."""

    name = tables.TemplateColumn(
        verbose_name="Module",
        template_code='{% if record.url %}<a href="{{ record.url }}">{{ value }}</a>{% else %}{{ value }}{% endif %}',
    )
    revision = tables.Column()
    source = tables.Column(verbose_name="Source")
    features = tables.Column()
    deviations = tables.Column()

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangModule
        fields = ("name", "revision", "source", "features", "deviations")
        default_columns = fields
        orderable = False
        empty_text = "No modules."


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
    compile_status = tables.TemplateColumn(
        template_code=(
            '{% include "nautobot_golden_config_extension_yang/inc/compile_status.html" '
            "with status=record.compile_status label=record.get_compile_status_display %}"
        ),
    )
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


# Nautobot's location tree (`LOCATION_TREE_LINK`), for config paths: each node expands to its children in place.
YANG_PATH_TREE_LINK = """
{% load helpers %}
{% spaceless %}
    {% if not table.hide_hierarchy_ui %}
        {% with children_exists=record.children.exists %}
            {% for i in record.tree_depth|as_range %}
                <span class="nb-subtree"></span>
            {% endfor %}
            {% if table_expandable|default:False %}
                {% if children_exists %}
                    <button aria-expanded="false"
                            class="nb-subtree nb-subtree-expandable"
                            hx-get="{% url 'plugins:nautobot_golden_config_extension_yang:yangpath_children' pk=record.pk %}"
                            hx-indicator="closest .table-responsive"
                            hx-select=".table-responsive tr"
                            hx-select-oob="none"
                            hx-swap="afterend"
                            hx-target="closest tr"
                            type="button"
                    ><span class="visually-hidden">Show paths below {{ record.node_name }}</span></button>
                {% else %}
                    <span class="nb-subtree nb-subtree-not-expandable"></span>
                {% endif %}
            {% endif %}
            <a href="{{ record.get_absolute_url }}"><code>{{ record.node_name }}</code></a>
            {% if table_expandable|default:False and children_exists %}
                <span class="float-end">
                    <a class="px-5 py-4" href="{% url 'plugins:nautobot_golden_config_extension_yang:yangpath_list' %}?subtree={{ record.pk }}" title="Filter to this path and everything below it">
                        <span aria-hidden="true" class="mdi mdi-table-filter nb-mdi-xs"></span>
                        <span class="visually-hidden">Filter to {{ record.node_name }} and everything below it</span>
                    </a>
                </span>
            {% endif %}
        {% endwith %}
    {% else %}
        <a href="{{ record.get_absolute_url }}"><code>{{ record.path }}</code></a>
    {% endif %}
{% endspaceless %}
"""


class YangPathTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangPath: a tree of nodes, or full paths when a filter breaks the tree."""

    name = tables.TemplateColumn(
        template_code=YANG_PATH_TREE_LINK,
        verbose_name="Node",
        orderable=False,
        attrs={"td": {"class": "nb-tree-element text-nowrap", "data-pk": lambda record: str(record.pk)}},
    )
    path = tables.TemplateColumn(template_code="<code>{{ value }}</code>")
    yang_schema = tables.Column(linkify=True, verbose_name="Schema")
    module = tables.TemplateColumn(
        template_code='<a href="{{ record.module_source_url }}" title="Open the module source">{{ value }}</a>'
    )
    description = tables.Column(attrs={"td": {"class": "text-wrap"}})

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangPath
        fields = ("name", "path", "kind", "type", "module", "description", "yang_schema")
        default_columns = ("name", "kind", "type", "module", "yang_schema")
