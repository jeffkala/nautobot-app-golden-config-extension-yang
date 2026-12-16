"""The reviewed control catalog (SPEC 13.3): one canonical path per control and platform."""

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


@cache
def _controls() -> tuple[dict, ...]:
    return tuple(yaml.safe_load(CATALOG_FILE.read_text())["controls"])


def catalog_entries(network_driver: str) -> list[CatalogEntry]:
    """Return the catalog controls mapped to a path for the platform `network_driver`."""
    entries = []
    for control in _controls():
        mapping = control.get("platforms", {}).get(network_driver, {})
        if mapping.get("path"):
            entries.append(
                CatalogEntry(control["id"], control["title"], mapping["path"], mapping.get("compare", "value"))
            )
    return entries


def catalog_paths(network_driver: str) -> list[str]:
    """Return the canonical paths of the controls mapped for `network_driver`."""
    return [entry.path for entry in catalog_entries(network_driver)]
