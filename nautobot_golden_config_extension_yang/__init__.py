"""App declaration for nautobot_golden_config_extension_yang."""

# Metadata is inherited from Nautobot. If not including Nautobot in the environment, this should be added
from importlib import metadata

from nautobot.apps import NautobotAppConfig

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
    searchable_models = ["yangmodule", "yangruleextension"]


config = GoldenConfigExtensionYangConfig  # pylint:disable=invalid-name
