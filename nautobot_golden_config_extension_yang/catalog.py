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
    rule_path: str = ""  # The path rules use when it needs list keys the schema path cannot carry.

    @property
    def compliance_path(self) -> str:
        """The canonical path a compliance rule for this control uses."""
        return self.rule_path or self.path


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
SNIPPETS_DIR = Path(__file__).parent / "catalog" / "snippets"


@dataclass(frozen=True)
class ReviewedMapping:
    """A control's CLI and the native and OpenConfig paths the lab showed it changes (SPEC Phase 1.5 step 3)."""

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


@dataclass(frozen=True)
class ControlCoverage:
    """How one catalog control is enforced on a platform (SPEC Phase 1.5 step 6)."""

    control: str
    title: str
    status: str  # One of COVERAGE_STATUSES.
    path: str = ""
    detail: str = ""
    openconfig_paths: tuple[str, ...] = ()


COVERAGE_STATUSES = {
    "openconfig": "OpenConfig path",
    "native": "Native path",
    "cli": "No YANG path (CLI rule needed)",
    "not-applicable": "Not applicable",
    "unmapped": "Not mapped yet",
}


def coverage(network_driver: str) -> list[ControlCoverage]:
    """Classify every catalog control for `network_driver`: OpenConfig, native, CLI only, N/A or unmapped."""
    reviewed = {mapping.control: mapping for mapping in reviewed_mappings(network_driver)}
    rows = []
    for control in _controls():
        mapping = control.get("platforms", {}).get(network_driver, {})
        openconfig = reviewed[control["id"]].openconfig if control["id"] in reviewed else ()
        if mapping.get("path"):
            status = "openconfig" if mapping["path"].startswith("openconfig-") else "native"
            detail = mapping.get("notes", "")
        elif mapping.get("not_applicable"):
            status, detail = "not-applicable", mapping["not_applicable"]
        elif mapping.get("cli_only"):
            status, detail = "cli", mapping["cli_only"]
        else:
            status, detail = "unmapped", ""
        rows.append(
            ControlCoverage(
                control=control["id"],
                title=control["title"],
                status=status,
                path=mapping.get("rule_path") or mapping.get("path", ""),
                detail=detail,
                openconfig_paths=openconfig,
            )
        )
    return rows


def catalog_drivers() -> list[str]:
    """Return the network drivers the catalog maps any control for."""
    return sorted({driver for control in _controls() for driver in control.get("platforms", {})})
