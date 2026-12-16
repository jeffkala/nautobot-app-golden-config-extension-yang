"""Tests for the app's registration alongside its required apps."""

from django.apps import apps
from django.test import SimpleTestCase

from nautobot_golden_config_extension_yang import GoldenConfigExtensionYangConfig, __version__


class AppConfigTest(SimpleTestCase):
    """The app loads alongside Golden Config and nautobot-plugin-nornir."""

    def test_app_is_registered_with_its_version(self):
        app_config = apps.get_app_config("nautobot_golden_config_extension_yang")
        self.assertIsInstance(app_config, GoldenConfigExtensionYangConfig)
        self.assertEqual(app_config.version, __version__)

    def test_required_apps_are_installed(self):
        for app_label in ("nautobot_golden_config", "nautobot_plugin_nornir"):
            with self.subTest(app_label=app_label):
                self.assertTrue(apps.is_installed(app_label))
