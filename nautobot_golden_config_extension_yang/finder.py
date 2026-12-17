"""Find YANG paths for a CLI line or keyword (MH-4) and suggest paths for rules (SPEC Phase 4, Q5).

Two sources, both usable without a device:

- **Reviewed mappings** shipped with the catalog: the paths the lab showed a control's CLI changes.
- **Schema search** over the indexes of the platform's SchemaSets: paths whose node names contain the words.

Results rank by relevance, then verified before unverified, then OpenConfig before native: the Q5 policy of
preferring verified OpenConfig and falling back to native, applied only between equally relevant paths so a better
native match is never hidden.
"""

import re
from dataclasses import dataclass

from django.db.models import Q
from nautobot.dcim.models import Platform
from yang_adapters import paths

from nautobot_golden_config_extension_yang.catalog import reviewed_mappings
from nautobot_golden_config_extension_yang.choices import TrackedPathStatusChoices
from nautobot_golden_config_extension_yang.models import SchemaSet, TrackedPath
from nautobot_golden_config_extension_yang.schema_index import schema_index

# CLI verbs and fillers that say nothing about the node.
STOP_WORDS = {"set", "delete", "no", "info", "show", "configure", "config"}
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
WORD = re.compile(r"[a-z][a-z0-9_-]*")
MAX_RESULTS = 25
REVIEWED_BONUS = 1.0
MIN_SCHEMA_SCORE = 0.5


@dataclass(frozen=True)
class PathMatch:  # pylint: disable=too-many-instance-attributes
    """A candidate path for the words searched."""

    path: str
    family: str  # "openconfig" or "native"
    source: str  # "reviewed" or "schema"
    score: float
    status: str  # A TrackedPathStatusChoices value, or "" when no SchemaSet tracks the path.
    kind: str = ""
    control: str = ""
    cli: str = ""

    @property
    def verified(self) -> bool:
        """Whether a verification probe found data at the path."""
        return self.status == TrackedPathStatusChoices.VERIFIED


def words(text: str) -> set[str]:
    """The node-name words of a CLI line or keyword list: lowercase, values and quoted strings dropped."""
    return {word for word in WORD.findall(QUOTED.sub(" ", text.lower())) if word not in STOP_WORDS}


def family(path: str) -> str:
    """`openconfig` for paths in OpenConfig modules, else `native`."""
    return "openconfig" if path.startswith("openconfig-") else "native"


def platform_schema_sets(platform: Platform) -> list[SchemaSet]:
    """The SchemaSets bound to the platform's software versions, newest discovery first."""
    return list(SchemaSet.objects.filter(bindings__software_version__platform=platform).distinct().order_by("-created"))


def _statuses(schema_sets: list[SchemaSet]) -> dict[str, str]:
    """Each tracked path's best verification status across `schema_sets` (verified wins)."""
    rank = {TrackedPathStatusChoices.VERIFIED: 0, TrackedPathStatusChoices.EMPTY: 1}
    statuses: dict[str, str] = {}
    rows = TrackedPath.objects.filter(schema_set__in=schema_sets).values_list("canonical_path", "status")
    for path, status in rows:
        if path not in statuses or rank.get(status, 9) < rank.get(statuses[path], 9):
            statuses[path] = status
    return statuses


def _segment_words(path: str) -> set[str]:
    names = {segment.rpartition(":")[2].split("[", 1)[0] for segment in path.split("/")}
    return names | {part for name in names for part in name.split("-")}


def _reviewed_matches(platform: Platform, wanted: set[str], statuses: dict[str, str]) -> dict[str, PathMatch]:
    """Paths of reviewed mappings whose CLI shares words with the search, scored by word overlap plus a bonus."""
    matches: dict[str, PathMatch] = {}
    for mapping in reviewed_mappings(platform.network_driver):
        for line in mapping.cli:
            line_words = words(line)
            score = len(wanted & line_words) / len(wanted | line_words) if line_words else 0
            if not score:
                continue
            for path in (*mapping.native, *mapping.openconfig):
                match = PathMatch(
                    path=path,
                    family=family(path),
                    source="reviewed",
                    score=round(score + REVIEWED_BONUS, 3),
                    status=statuses.get(path.split("[", 1)[0], ""),
                    control=mapping.control,
                    cli=line,
                )
                if path not in matches or match.score > matches[path].score:
                    matches[path] = match
    return matches


def _schema_matches(schema_sets, wanted: set[str], statuses: dict[str, str], config_only: bool, known) -> dict:
    """Schema paths whose node names cover enough of the search; `known` paths are skipped."""
    matches: dict[str, PathMatch] = {}
    for schema_set in schema_sets:
        for path, info in schema_index(schema_set).items():
            if path in known or path in matches or (config_only and not info.config):
                continue
            score = len(wanted & _segment_words(path)) / len(wanted)
            if score < MIN_SCHEMA_SCORE:
                continue
            # Prefer paths that end at a searched word, and shorter paths among equals.
            if path.rpartition("/")[2].rpartition(":")[2] in wanted:
                score += 0.25
            score -= path.count("/") * 0.01
            matches[path] = PathMatch(
                path=path,
                family=family(path),
                source="schema",
                score=round(score, 3),
                status=statuses.get(path, ""),
                kind=info.kind,
            )
    return matches


def find_paths(platform: Platform, text: str, *, config_only: bool = True) -> list[PathMatch]:
    """Return ranked candidate paths on `platform` for a CLI line or keywords."""
    wanted = words(text)
    if not wanted:
        return []
    schema_sets = platform_schema_sets(platform)
    statuses = _statuses(schema_sets)
    matches = _reviewed_matches(platform, wanted, statuses)
    matches.update(_schema_matches(schema_sets, wanted, statuses, config_only, known=matches))
    ranked = sorted(
        matches.values(),
        key=lambda match: (-round(match.score, 1), not match.verified, match.family != "openconfig", match.path),
    )
    return ranked[:MAX_RESULTS]


def unverified_reason(platform: Platform, canonical_path: str) -> str:
    """Why a rule on `canonical_path` would target an unverified path on `platform` (MH-6), or `""` if verified."""
    tracked = TrackedPath.objects.filter(
        Q(canonical_path=canonical_path) | Q(canonical_path=_keyless(canonical_path)),
        schema_set__in=platform_schema_sets(platform),
    )
    if not tracked.exists():
        return "No verification probe has checked this path. Add it to a rule, re-run discovery, then verify."
    if tracked.filter(status=TrackedPathStatusChoices.VERIFIED).exists():
        return ""
    if not tracked.exclude(status=TrackedPathStatusChoices.ADVERTISED).exists():
        return "The path has not been probed yet. Run Verify YANG Tracked Paths."
    statuses = ", ".join(sorted(set(tracked.values_list("status", flat=True))))
    return f"Verification found no data at this path ({statuses})."


def _keyless(path: str) -> str:
    try:
        return paths.keyless(path)
    except paths.PathError:
        return path
