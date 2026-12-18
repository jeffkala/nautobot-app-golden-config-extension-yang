"""The reviewed control catalog: one canonical path per control and platform."""

from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml

CATALOG_FILE = Path(__file__).parent / "catalog" / "controls.yml"


@dataclass(frozen=True)
class CatalogEntry:
    """A control's mapping for one platform."""

    control: str
    title: str
    path: str
    compare: str = "value"
    rule_path: str = ""  # The path rules use when it needs list keys the schema path cannot carry.

    @property
    def compliance_path(self) -> str:
        """The canonical path a compliance rule for this control uses."""
        return self.rule_path or self.path


@cache
def controls() -> tuple[dict, ...]:
    """Return every control of the reviewed catalog, as written in the catalog file."""
    return tuple(yaml.safe_load(CATALOG_FILE.read_text())["controls"])


def catalog_entries(network_driver: str) -> list[CatalogEntry]:
    """Return the catalog controls mapped to a path for the platform `network_driver`."""
    entries = []
    for control in controls():
        mapping = control.get("platforms", {}).get(network_driver, {})
        if mapping.get("path"):
            entries.append(
                CatalogEntry(
                    control["id"],
                    control["title"],
                    mapping["path"],
                    mapping.get("compare", "value"),
                    mapping.get("rule_path", ""),
                )
            )
    return entries


def catalog_paths(network_driver: str) -> list[str]:
    """Return the canonical paths of the controls mapped for `network_driver`."""
    return [entry.path for entry in catalog_entries(network_driver)]


MAPPINGS_DIR = Path(__file__).parent / "catalog" / "mappings"


@dataclass(frozen=True)
class ReviewedMapping:
    """A control's CLI and the native and OpenConfig paths the lab showed it changes."""

    control: str
    title: str
    cli: tuple[str, ...]
    native: tuple[str, ...]
    openconfig: tuple[str, ...]


@cache
def reviewed_mappings(network_driver: str) -> tuple[ReviewedMapping, ...]:
    """Return the reviewed CLI-to-path mappings shipped for `network_driver`, or none."""
    mapping_file = MAPPINGS_DIR / f"{network_driver}.yml"
    if not mapping_file.is_file():
        return ()
    return tuple(
        ReviewedMapping(
            control=control["id"],
            title=control["title"],
            cli=tuple(control.get("cli", ())),
            native=tuple(change["path"] for change in control.get("native", ())),
            openconfig=tuple(change["path"] for change in control.get("openconfig", ())),
        )
        for control in yaml.safe_load(mapping_file.read_text())["controls"]
        if control.get("status") == "mapped"
    )


SYNONYMS_DIR = Path(__file__).parent / "catalog" / "synonyms"


@cache
def synonyms(network_driver: str) -> dict[str, tuple[str, ...]]:
    """Return the CLI-word synonyms shipped for `network_driver`, or none.

    The file maps a word a CLI uses to the words its YANG nodes use instead, for example `logging: [log, syslog]`.
    Keys and values are single lowercase words, because the finder splits hyphenated words before matching.
    """
    synonyms_file = SYNONYMS_DIR / f"{network_driver}.yml"
    if not synonyms_file.is_file():
        return {}
    entries = yaml.safe_load(synonyms_file.read_text()).get("synonyms") or {}
    return {str(word).lower(): tuple(str(other).lower() for other in others) for word, others in entries.items()}
