"""The snippet pack renders through Golden Config's own YANG intended renderer and Jinja environment."""

from pathlib import Path

import yaml
from nautobot.apps.testing import TestCase
from nautobot_golden_config.utilities.helper import get_django_env
from nautobot_golden_config.utilities.yang import parse_yang_path, render_yang_intended
from yang_adapters import normalize

from nautobot_golden_config_extension_yang.catalog import SNIPPETS_DIR, catalog_entries

# Snippets for rules users create outside the catalog: the whole OpenConfig NTP container and native NTP.
NATIVE_NTP = "srl_nokia-system:system/srl_nokia-ntp:ntp"
EXTRA_PATHS = ("openconfig-system:system/ntp", NATIVE_NTP)
LAB_CONTEXT = Path(__file__).resolve().parents[2] / "lab" / "golden-config" / "config_context.yml"


def _render(canonical_path, context):
    return render_yang_intended(
        yang_path=parse_yang_path(normalize.canonical_to_restconf(canonical_path)),
        jinja_root=str(SNIPPETS_DIR),
        rendered_jinja_template="nokia_srl",
        # Golden Config's environment uses `trim_blocks` and `StrictUndefined`, which a plain one would not catch.
        jinja_env=get_django_env(),
        context={"config_context": context},
    )


class SnippetPackTest(TestCase):
    """Every SR Linux catalog control has a snippet that Golden Config renders into its rule's document."""

    def test_baseline_renders_a_document_per_control(self):
        baseline = yaml.safe_load(LAB_CONTEXT.read_text())
        for entry in catalog_entries("nokia_srl"):
            with self.subTest(control=entry.control):
                self.assertTrue(_render(entry.compliance_path, baseline), "the lab baseline sets every control")

    def test_missing_baseline_renders_without_errors(self):
        for path in (*(entry.compliance_path for entry in catalog_entries("nokia_srl")), *EXTRA_PATHS):
            with self.subTest(path=path):
                _render(path, {})

    def test_native_ntp_matches_the_lab_backup_shape(self):
        document = _render(NATIVE_NTP, yaml.safe_load(LAB_CONTEXT.read_text()))
        self.assertEqual(
            document,
            {
                "srl_nokia-ntp:ntp": {
                    "admin-state": "enable",
                    "network-instance": "mgmt",
                    "ntp-key": [{"key-id": 1, "key-type": "NTP_AUTH_SHA256", "key-value": "<masked>"}],
                    "server": [{"address": "192.0.2.1", "key-id": 1}],
                }
            },
        )

    def test_ntp_without_keys_renders_no_authentication(self):
        # The whole-container snippet backs rules created on the CLI-to-Path Finder's reviewed NTP match.
        document = _render(
            "openconfig-system:system/ntp", {"security_baseline": {"ntp": {"servers": [{"address": "192.0.2.1"}]}}}
        )
        self.assertNotIn("ntp-keys", document["openconfig-system:ntp"])
