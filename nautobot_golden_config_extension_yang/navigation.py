"""Menu items."""

from nautobot.apps.ui import NavMenuAddButton, NavMenuGroup, NavMenuItem, NavMenuTab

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
                    _item("yangruleextension", "YANG Rules", add=True),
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
