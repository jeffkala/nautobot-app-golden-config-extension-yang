"""Test the control pack: generated Golden Config properties and the intended template that renders them."""

from pathlib import Path

import yaml
from jinja2 import FileSystemLoader
from nautobot.apps.testing import TestCase
from nautobot_golden_config.utilities.helper import get_django_env

from nautobot_golden_config_extension_yang.catalog import catalog_entries, reviewed_mappings
from nautobot_golden_config_extension_yang.dispatcher import intended_document
from nautobot_golden_config_extension_yang.pack import PACK_DIR, pack_drivers, pack_files

LAB_CONTEXT = Path(__file__).resolve().parents[2] / "lab" / "golden-config" / "config_context.yml"


def render(driver, config_context):
    """Render the driver's intended template the way Golden Config's intended job does."""
    # Golden Config's environment uses `trim_blocks` and `StrictUndefined`, which a plain one would not catch.
    env = get_django_env()
    env.loader = FileSystemLoader(str(PACK_DIR))
    return env.get_template(f"{driver}.j2").render(config_context=config_context)


class ControlPackTest(TestCase):
    """The committed pack is what `pack.py` generates, and every SR Linux control renders into its rule's key."""

    def test_committed_files_match_the_catalog(self):
        self.assertEqual(pack_drivers(), ["nokia_srl"])
        for relative, text in pack_files().items():
            with self.subTest(file=relative):
                self.assertEqual(
                    (PACK_DIR / relative).read_text(encoding="utf8"),
                    text,
                    "Run `python -m nautobot_golden_config_extension_yang.pack` after changing the catalog.",
                )

    def test_rules_are_json_rules_with_custom_compliance_and_remediation(self):
        rules = yaml.safe_load((PACK_DIR / "golden_config/compliance_rules/nokia_srl.yml").read_text())
        features = yaml.safe_load((PACK_DIR / "golden_config/compliance_features/yang_controls.yml").read_text())
        self.assertEqual(
            [rule["match_config"] for rule in rules], [entry.compliance_path for entry in catalog_entries("nokia_srl")]
        )
        self.assertEqual({rule["feature_slug"] for rule in rules}, {feature["slug"] for feature in features})
        for rule in rules:
            with self.subTest(rule=rule["feature_slug"]):
                self.assertEqual(rule["config_type"], "json")
                self.assertTrue(rule["custom_compliance"])
                self.assertTrue(rule["config_remediation"])

    def test_lab_baseline_renders_a_document_per_rule(self):
        document = intended_document(render("nokia_srl", yaml.safe_load(LAB_CONTEXT.read_text())))
        paths = [entry.compliance_path for entry in catalog_entries("nokia_srl")]
        self.assertEqual(list(document), paths)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(document[path], "the lab baseline sets every control")

    def test_missing_baseline_renders_without_errors(self):
        document = intended_document(render("nokia_srl", {}))
        self.assertEqual(list(document), [entry.compliance_path for entry in catalog_entries("nokia_srl")])

    def test_mapped_controls_have_reviewed_cli(self):
        reviewed = {mapping.control for mapping in reviewed_mappings("nokia_srl")}
        self.assertEqual(reviewed, {entry.control for entry in catalog_entries("nokia_srl")})
        self.assertEqual(reviewed_mappings("no_such_driver"), ())
