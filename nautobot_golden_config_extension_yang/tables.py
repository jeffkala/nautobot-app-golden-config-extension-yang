"""Tables for nautobot_golden_config_extension_yang."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, TagColumn, ToggleColumn
from nautobot.apps.templatetags import placeholder
from nautobot.core.tables import OverviewColumn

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
        show_row_overviews = False


PATH_MATCH_SOURCE = (
    '{% if record.match.source == "reviewed" %}'
    '{% include "nautobot_golden_config_extension_yang/inc/badge.html" with color="primary" '
    'label="Lab-verified mapping" title="The app\'s catalog maps this CLI to this path; the mapping was proven on the '
    'SR Linux lab and reviewed." %}'
    "{% else %}"
    '{% include "nautobot_golden_config_extension_yang/inc/badge.html" with color="secondary" '
    'label="Name or description match" title="Words of the CLI line match this path\'s node names or its YANG '
    'description." %}'
    "{% endif %}"
    "{% if record.match.used_module %}"
    '{% include "nautobot_golden_config_extension_yang/inc/badge.html" with color="info" '
    'label="Module in your rules" title="Your rules on this platform already check paths in this path\'s module, so '
    'it ranks first." %}'
    "{% endif %}"
)
PATH_MATCH_MODULE = (
    "{% if record.stored %}"
    '<a href="{{ record.module_source_url }}" '
    'title="Open the source of {{ record.module }}">'
    '<span class="mdi mdi-file-code-outline" aria-hidden="true"></span>'
    '<span class="visually-hidden">Open the source of {{ record.module }}</span></a>'
    "{% endif %}"
)


APP = "plugins:nautobot_golden_config_extension_yang"


def _path_status_column(verbose_name: str) -> tables.TemplateColumn:
    return tables.TemplateColumn(
        verbose_name=verbose_name,
        template_code='{% include "nautobot_golden_config_extension_yang/inc/path_status.html" with status=value %}',
    )


class StoredPathOverviewColumn(OverviewColumn):
    """Core's row overview toggle, left out of rows for paths no stored schema has."""

    def render(self, record, table, value, bound_column, **kwargs):
        """Render the toggle only for a stored path."""
        if not record.stored:
            return ""
        return super().render(record=record, table=table, value=value, bound_column=bound_column, **kwargs)


# Rows are finder matches, shown as the `YangPath` records whose overview they expand to; `Meta.model` is
# `YangPath` for that overview, so the name follows what the table lists.
class PathMatchTable(BaseTable):  # pylint: disable=nb-sub-class-name
    # pylint: disable=R0903
    """CLI-to-Path Finder matches for one CLI line, in rank order, with each path's status per schema.

    Rows are `YangPath` records of the newest schema that has the path, or unsaved ones for a lab-verified mapping
    no stored schema has. Each carries `match` (its `PathMatch`), `ticked`, `stored`, and `schema_<n>`, its status
    on the n-th of `schemas`.
    """

    use = tables.TemplateColumn(
        verbose_name="",
        template_code=(
            '<input type="checkbox" class="form-check-input" name="path" value="{{ record.match.path }}" '
            'aria-label="Use {{ record.match.path }}"{% if record.ticked %} checked{% endif %}>'
        ),
        attrs={"td": {"class": "nb-w-0"}},
    )
    path = tables.TemplateColumn(
        template_code=(
            "<code>{{ record.match.path }}</code>"
            '{% if record.match.cli %}<div class="text-muted small">{{ record.match.cli }}</div>{% endif %}'
        ),
    )
    match = tables.TemplateColumn(verbose_name="Match", template_code=PATH_MATCH_SOURCE)
    module = tables.TemplateColumn(
        verbose_name="Module", template_code=PATH_MATCH_MODULE, attrs={"td": {"class": "nb-w-0"}}
    )

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangPath
        fields = ("use", "path", "match", "module")
        sequence = ("overview", "use", "path", "match", "module", "...")
        orderable = False
        empty_text = "No matching paths."

    def __init__(self, *args, schemas=(), **kwargs):
        """Add the row overview toggle, and one status column per schema."""
        extra_columns = [
            ("overview", StoredPathOverviewColumn(url_name=f"{APP}:yangpath_overview")),
            *((f"schema_{index}", _path_status_column(str(schema))) for index, schema in enumerate(schemas)),
        ]
        super().__init__(
            *args,
            extra_columns=extra_columns,
            row_overviews_visibility=BaseTable.RowOverviewsVisibility.HIDE,
            configurable=False,
            **kwargs,
        )


class YangModuleTable(BaseTable):
    # pylint: disable=R0903
    """Table for YangModule."""

    pk = ToggleColumn()
    name = tables.Column(linkify=True)
    tags = TagColumn(url_name="plugins:nautobot_golden_config_extension_yang:yangmodule_list")
    actions = ButtonsColumn(models.YangModule, buttons=("changelog", "delete"))

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangModule
        fields = ("pk", "name", "revision", "sha256", "tags", "actions")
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
    modules = tables.Column(accessor="module_count", verbose_name="Modules", orderable=False)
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
        return ", ".join(value) or placeholder(None)


def schema_choice_column(selected_pk, several: bool) -> tables.TemplateColumn:
    """The YANG tab's buttons for a schema row: show it (when the version has several), and its upgrade impact."""
    return tables.TemplateColumn(
        verbose_name="",
        attrs={"td": {"class": "text-end text-nowrap"}},
        extra_context={"selected_pk": selected_pk, "several": several},
        template_code=(
            "{% if several %}{% if record.pk == selected_pk %}"
            '<span class="btn btn-sm btn-secondary disabled">Shown</span>'
            "{% else %}"
            '<a class="btn btn-sm btn-outline-secondary" href="?tab=yang&amp;schema={{ record.pk }}">Show</a>'
            "{% endif %}{% endif %} "
            '<a class="btn btn-sm btn-outline-secondary" '
            "href=\"{% url 'plugins:nautobot_golden_config_extension_yang:yangschema_upgrade_impact' pk=record.pk %}"
            '?tab=upgrade_impact">Upgrade Impact</a>'
        ),
    )


PATH_STATUS = '{% include "nautobot_golden_config_extension_yang/inc/path_status.html" with status=record.status %}'


# Rows are a schema's rule path statuses (`views.path_rows`), not records; `Meta.model` is set because
# `ObjectsTablePanel` reads it, and they are paths, so the name follows what the table lists.
class RulePathTable(BaseTable):  # pylint: disable=nb-sub-class-name
    # pylint: disable=R0903
    """What discovery read at each rule path of one schema: rows are entries of `YangSchema.path_status`."""

    path = tables.TemplateColumn(template_code="<code>{{ value }}</code>")
    status = tables.TemplateColumn(template_code=PATH_STATUS)
    kind = tables.Column()
    type = tables.Column()
    detail = tables.Column(attrs={"td": {"class": "text-wrap"}})

    class Meta(BaseTable.Meta):
        """Meta attributes."""

        model = models.YangPath
        fields = ("path", "status", "kind", "type", "detail")
        default_columns = fields
        orderable = False
        empty_text = "No catalog or rule paths for this platform."
        show_row_overviews = False


# Nautobot's location tree (`LOCATION_TREE_LINK`), for config paths: each node expands to its children in place.
YANG_PATH_TREE_LINK = """
{% load helpers %}
{% spaceless %}
    {% if not table.hide_hierarchy_ui %}
        {% with children_exists=record.has_children %}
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
        # As core's location tree: a row's caret expands its children.
        show_row_overviews = False
