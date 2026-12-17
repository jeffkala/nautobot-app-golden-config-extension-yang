"""Find YANG paths for a CLI line or keyword, and suggest paths for rules.

Two sources, both usable without a device:

- **Reviewed mappings** shipped with the catalog: the paths the lab showed a control's CLI changes.
- **Schema search** over the indexes of the platform's YANG schemas: paths whose node names contain the words.

Results rank by relevance, then verified before unverified, then OpenConfig before native. Prefer verified
OpenConfig paths over native ones, but only between equally relevant matches, so a better native match is never
hidden.
"""

import re
from dataclasses import dataclass

from nautobot.dcim.models import Platform
from yang_adapters import paths

from nautobot_golden_config_extension_yang.catalog import reviewed_mappings
from nautobot_golden_config_extension_yang.choices import PathStatusChoices
from nautobot_golden_config_extension_yang.models import YangSchema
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
    status: str  # A PathStatusChoices value, or "" when discovery has not read the path.
    kind: str = ""
    control: str = ""
    cli: str = ""

    @property
    def verified(self) -> bool:
        """Whether discovery read data at the path."""
        return self.status == PathStatusChoices.VERIFIED


def words(text: str) -> set[str]:
    """Return the node-name words of a CLI line or keyword list: lowercase, values and quoted strings dropped."""
    return {word for word in WORD.findall(QUOTED.sub(" ", text.lower())) if word not in STOP_WORDS}


def family(path: str) -> str:
    """Return `openconfig` for paths in OpenConfig modules, else `native`."""
    return "openconfig" if path.startswith("openconfig-") else "native"


def platform_schemas(platform: Platform, user) -> list[YangSchema]:
    """Return the YANG schemas `user` may view of the platform's software versions, newest discovery first."""
    return list(
        YangSchema.objects.restrict(user, "view").filter(software_version__platform=platform).order_by("-discovered_at")
    )


def keyless(path: str) -> str:
    """Return `path` without list keys, or `path` itself when it does not parse."""
    try:
        return paths.keyless(path)
    except paths.PathError:
        return path


def _statuses(schemas: list[YangSchema]) -> dict[str, str]:
    """Each path's best discovery status across `schemas` (verified wins), keyed by its path without list keys."""
    rank = {PathStatusChoices.VERIFIED: 0, PathStatusChoices.EMPTY: 1}
    statuses: dict[str, str] = {}
    for yang_schema in schemas:
        for path, entry in yang_schema.path_status.items():
            key, status = keyless(path), entry.get("status", "")
            if key not in statuses or rank.get(status, 9) < rank.get(statuses[key], 9):
                statuses[key] = status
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
                    status=statuses.get(keyless(path), ""),
                    control=mapping.control,
                    cli=line,
                )
                if path not in matches or match.score > matches[path].score:
                    matches[path] = match
    return matches


def _schema_matches(schemas, wanted: set[str], statuses: dict[str, str], config_only: bool, known) -> dict:
    """Schema paths whose node names cover enough of the search; `known` paths are skipped."""
    matches: dict[str, PathMatch] = {}
    for yang_schema in schemas:
        for path, info in schema_index(yang_schema).items():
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


def find_paths(platform: Platform, text: str, user, *, config_only: bool = True) -> list[PathMatch]:
    """Return ranked candidate paths on `platform` for a CLI line or keywords, from the schemas `user` may view."""
    wanted = words(text)
    if not wanted:
        return []
    schemas = platform_schemas(platform, user)
    statuses = _statuses(schemas)
    matches = _reviewed_matches(platform, wanted, statuses)
    matches.update(_schema_matches(schemas, wanted, statuses, config_only, known=matches))
    ranked = sorted(
        matches.values(),
        key=lambda match: (-round(match.score, 1), not match.verified, match.family != "openconfig", match.path),
    )
    return ranked[:MAX_RESULTS]
