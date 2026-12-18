"""App declaration for nautobot_golden_config_extension_yang."""

# Metadata is inherited from Nautobot. If not including Nautobot in the environment, this should be added
from importlib import metadata

from nautobot.apps import NautobotAppConfig, nautobot_database_ready

__version__ = metadata.version("nautobot-app-golden-config-extension-yang")


class GoldenConfigExtensionYangConfig(NautobotAppConfig):
    """App configuration for the nautobot_golden_config_extension_yang app."""

    name = "nautobot_golden_config_extension_yang"
    verbose_name = "Golden Config – YANG Extension"
    version = __version__
    author = "Jeff Kala"
    description = "Model-driven (YANG) compliance for Nautobot Golden Config."
    base_url = "golden-config-extension-yang"
    required_settings = []
    default_settings = {}
    docs_view_name = "plugins:nautobot_golden_config_extension_yang:docs"
    searchable_models = ["yangmodule", "yangschema"]

    def ready(self):
        """Create the app's Job Button once Nautobot's database is ready."""
        super().ready()
        # `signals` imports models. Django imports this module while it loads app configs, before any model can
        # be imported, so the import waits for `ready()`.
        from nautobot_golden_config_extension_yang.signals import (  # pylint: disable=import-outside-toplevel
            create_discovery_button,
        )

        nautobot_database_ready.connect(create_discovery_button, sender=self)


config = GoldenConfigExtensionYangConfig  # pylint:disable=invalid-name
