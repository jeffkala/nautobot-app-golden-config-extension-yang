"""Menu items."""

from nautobot.apps.ui import NavMenuAddButton, NavMenuButton, NavMenuGroup, NavMenuItem, NavMenuTab

APP = "nautobot_golden_config_extension_yang"


def _item(model, name, add=False):
    """Menu item for a model list view, with an add button for user-editable models."""
    buttons = (NavMenuAddButton(link=f"plugins:{APP}:{model}_add", permissions=[f"{APP}.add_{model}"]),) if add else ()
    return NavMenuItem(
        link=f"plugins:{APP}:{model}_list", name=name, permissions=[f"{APP}.view_{model}"], buttons=buttons
    )


menu_items = (
    NavMenuTab(
        name="Golden Config",
        groups=(
            NavMenuGroup(
                name="YANG",
                weight=500,
                items=(
                    NavMenuItem(
                        link=f"plugins:{APP}:yangruleextension_list",
                        name="YANG Rules",
                        permissions=[f"{APP}.view_yangruleextension"],
                        buttons=(
                            NavMenuButton(
                                link=f"plugins:{APP}:yang_rule_create",
                                title="Create a YANG rule from a path",
                                icon_class="mdi mdi-plus-thick",
                                permissions=[
                                    f"{APP}.add_yangruleextension",
                                    "nautobot_golden_config.add_compliancerule",
                                ],
                            ),
                        ),
                    ),
                    NavMenuItem(
                        link=f"plugins:{APP}:cli_path_finder",
                        name="CLI-to-Path Finder",
                        permissions=[f"{APP}.view_trackedpath"],
                    ),
                    NavMenuItem(
                        link=f"plugins:{APP}:control_coverage",
                        name="Control Coverage",
                        permissions=[f"{APP}.view_yangruleextension"],
                    ),
                    _item("driftacceptance", "Drift Acceptances", add=True),
                    NavMenuItem(
                        link=f"plugins:{APP}:drift_report",
                        name="Drift Report",
                        permissions=["nautobot_golden_config.view_configcompliance", f"{APP}.view_driftacceptance"],
                    ),
                    _item("yangplatformsetting", "Platform Protocols", add=True),
                    _item("schemabinding", "Schema Bindings", add=True),
                    _item("schemaset", "Schema Sets"),
                    _item("moduleadoption", "Module Adoptions"),
                    _item("yangmodule", "YANG Modules"),
                    _item("trackedpath", "Tracked Paths"),
                ),
            ),
        ),
    ),
)
