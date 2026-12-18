"""Menu items: one YANG group under Golden Config (ADR-0042)."""

from nautobot.apps.ui import NavMenuGroup, NavMenuItem, NavMenuTab

APP = "nautobot_golden_config_extension_yang"

menu_items = (
    NavMenuTab(
        name="Golden Config",
        groups=(
            NavMenuGroup(
                name="YANG",
                weight=500,
                items=(
                    NavMenuItem(
                        link=f"plugins:{APP}:yangschema_list",
                        name="YANG Schemas",
                        weight=100,
                        permissions=[f"{APP}.view_yangschema"],
                    ),
                    NavMenuItem(
                        link=f"plugins:{APP}:cli_path_finder",
                        name="CLI-to-Path Finder",
                        weight=200,
                        permissions=[f"{APP}.view_yangschema"],
                    ),
                    NavMenuItem(
                        link=f"plugins:{APP}:yangpath_list",
                        name="YANG Paths",
                        # Open at the top-level paths; each expands to the tree below it.
                        query_params={"max_depth": 1},
                        weight=250,
                        permissions=[f"{APP}.view_yangpath"],
                    ),
                    NavMenuItem(
                        link=f"plugins:{APP}:yangmodule_list",
                        name="YANG Modules",
                        weight=300,
                        permissions=[f"{APP}.view_yangmodule"],
                    ),
                ),
            ),
        ),
    ),
)
