"""Content added to core Nautobot and Golden Config pages."""

from django.urls import reverse
from django.utils.html import format_html
from nautobot.apps.ui import DistinctViewTab, TemplateExtension

APP = "nautobot_golden_config_extension_yang"
BUTTON_LABEL = "Add YANG Rule from CLI"


class SoftwareVersionYangTab(TemplateExtension):  # pylint: disable=abstract-method
    """A YANG tab on the Software Version detail page."""

    model = "dcim.softwareversion"
    object_detail_tabs = [
        DistinctViewTab(
            weight=1000,
            tab_id="yang",
            label="YANG",
            url_name=f"plugins:{APP}:softwareversion_yang",
        ),
    ]


class ComplianceRuleListButtons(TemplateExtension):  # pylint: disable=abstract-method
    """An "Add YANG Rule from CLI" button on Golden Config's compliance rule list (ADR-0049)."""

    model = "nautobot_golden_config.compliancerule"

    def list_buttons(self):
        """Link to the CLI-to-Path Finder, or show the button disabled with the permission the user lacks."""
        user = self.context["request"].user
        missing = [
            reason
            for permission, reason in (
                ("nautobot_golden_config.add_compliancerule", "add compliance rules"),
                (f"{APP}.view_yangschema", "view YANG schemas"),
            )
            if not user.has_perm(permission)
        ]
        if missing:
            # A disabled button shows no tooltip, so the reason sits on a wrapper.
            return format_html(
                '<span title="{}"><button type="button" class="btn btn-primary" disabled>'
                '<span class="mdi mdi-console-line" aria-hidden="true"></span> {}</button></span>',
                f"You need permission to {' and '.join(missing)}.",
                BUTTON_LABEL,
            )
        return format_html(
            '<a href="{}" class="btn btn-primary"><span class="mdi mdi-console-line" aria-hidden="true"></span> {}</a>',
            reverse(f"plugins:{APP}:cli_path_finder"),
            BUTTON_LABEL,
        )


template_extensions = [SoftwareVersionYangTab, ComplianceRuleListButtons]
