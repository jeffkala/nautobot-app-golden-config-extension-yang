"""The control pack: Golden Config properties and an intended template generated from the catalog (ADR-0046).

The pack folder, `catalog/pack/`, is laid out as a Git repository that provides both "Golden Config properties"
(`golden_config/compliance_features/`, `golden_config/compliance_rules/`) and "Jinja templates" (one
`<network driver>.j2` per platform, which includes one snippet per control from `snippets/<network driver>/`).
Run `python -m nautobot_golden_config_extension_yang.pack` after changing `catalog/controls.yml`; a unit test
fails while the committed files differ from what this module generates.
"""

from pathlib import Path

import yaml

from nautobot_golden_config_extension_yang.catalog import CATALOG_FILE, catalog_entries, controls

PACK_DIR = CATALOG_FILE.parent / "pack"
FEATURES_FILE = "golden_config/compliance_features/yang_controls.yml"
HEADER = "# Generated from catalog/controls.yml by `python -m nautobot_golden_config_extension_yang.pack`.\n"


def pack_drivers() -> list[str]:
    """Return the network drivers with a snippet folder in the pack."""
    return sorted(path.name for path in (PACK_DIR / "snippets").iterdir() if path.is_dir())


class _QuotedDumper(yaml.SafeDumper):  # pylint: disable=too-many-ancestors
    """Double-quote string values, as the repository's yamllint requires; keys stay plain."""

    def represent_mapping(self, tag, mapping, flow_style=None):
        """Represent the mapping, then unquote its keys."""
        node = super().represent_mapping(tag, mapping, flow_style)
        for key, _value in node.value:
            key.style = None
        return node


_QuotedDumper.add_representer(
    str, lambda dumper, value: dumper.represent_scalar("tag:yaml.org,2002:str", value, style='"')
)


def _dump(data) -> str:
    body = yaml.dump(data, Dumper=_QuotedDumper, sort_keys=False, allow_unicode=True, width=120)
    return HEADER + "---\n" + body


def _features(drivers: list[str]) -> list[dict]:
    mapped = {entry.control for driver in drivers for entry in catalog_entries(driver)}
    return [
        {"name": control["id"], "slug": control["id"], "description": control["title"]}
        for control in controls()
        if control["id"] in mapped
    ]


def _rules(driver: str) -> list[dict]:
    return [
        {
            "feature_slug": entry.control,
            "platform_network_driver": driver,
            "description": entry.title,
            "config_type": "json",
            "match_config": entry.compliance_path,
            "custom_compliance": True,
            "config_ordered": False,
            "config_remediation": True,
        }
        for entry in catalog_entries(driver)
    ]


def _template(driver: str) -> str:
    lines = [
        "{#- Generated from catalog/controls.yml by `python -m nautobot_golden_config_extension_yang.pack`.",
        f"    The intended YANG document of a `{driver}` device: one key per compliance rule path, each holding the",
        "    document its snippet renders. Golden Config's intended job renders this file, and the app's dispatcher",
        "    stores it as JSON. -#}",
    ]
    # `trim_blocks` drops the newline after `endfilter`, and `indent` indents even an empty snippet, so without the
    # explicit newline the next path would be indented under this one whenever a snippet renders nothing.
    for entry in catalog_entries(driver):
        lines += [
            f'"{entry.compliance_path}":',
            f'{{% filter indent(2, true) %}}{{% include "snippets/{driver}/{entry.control}.j2" %}}{{% endfilter %}}'
            '{{ "\\n" }}',
        ]
    return "\n".join(lines) + "\n"


def pack_files() -> dict[str, str]:
    """Return every generated file of the pack, keyed by its path in the pack folder."""
    drivers = pack_drivers()
    files = {FEATURES_FILE: _dump(_features(drivers))}
    for driver in drivers:
        files[f"golden_config/compliance_rules/{driver}.yml"] = _dump(_rules(driver))
        files[f"{driver}.j2"] = _template(driver)
    return files


def write_pack() -> list[Path]:
    """Write the generated files into the pack folder; return the paths written."""
    written = []
    for relative, text in pack_files().items():
        path = PACK_DIR / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf8")
        written.append(path)
    return written


if __name__ == "__main__":
    for written_path in write_pack():
        print(written_path)
