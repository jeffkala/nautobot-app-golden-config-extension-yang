"""Find YANG paths for CLI lines, to build Golden Config rules from CLI a user already knows (ADR-0049).

Two sources, both usable without a device:

- **Reviewed mappings** shipped with the catalog: the paths the lab showed a control's CLI changes.
- **Schema search** over the `YangPath` rows of the platform's schemas: config paths whose node names, or failing
  that their YANG descriptions, contain the words of the CLI line.

Results rank paths in modules the platform's rules already use first, then by relevance, then verified before
unverified, then OpenConfig before native. OpenConfig is preferred only between equally relevant matches, so a
better native match is never hidden.
"""

import re
from dataclasses import dataclass

from nautobot.dcim.models import Platform
from yang_adapters import paths

from nautobot_golden_config_extension_yang.catalog import reviewed_mappings, synonyms
from nautobot_golden_config_extension_yang.choices import PathStatusChoices
from nautobot_golden_config_extension_yang.models import YangPath, YangSchema
from nautobot_golden_config_extension_yang.rules import platform_paths

# CLI verbs and fillers that say nothing about the node.
STOP_WORDS = {"set", "delete", "no", "info", "show", "configure", "config"}
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
WORD = re.compile(r"[a-z][a-z0-9_-]*")
MAX_RESULTS = 25
REVIEWED_BONUS = 1.0
MIN_SCHEMA_SCORE = 0.5
# A word found only in a node's description counts half as much as one in its name.
DESCRIPTION_WEIGHT = 0.5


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
    description: str = ""
    used_module: bool = False  # Whether the path is in a module the platform's rules already use.
    module: str = ""  # The module that defines the path's node.

    @property
    def verified(self) -> bool:
        """Whether discovery read data at the path."""
        return self.status == PathStatusChoices.VERIFIED


def stem(word: str) -> str:
    """Return `word` without a plural `s`, so `servers` matches `server`; `address` and `aaa` stay as they are."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def words(text: str) -> set[str]:
    """Return the words of a CLI line: lowercase, values, quoted strings and verbs dropped, hyphenated words split."""
    found = {word for word in WORD.findall(QUOTED.sub(" ", text.lower())) if word not in STOP_WORDS}
    return {stem(part) for word in found for part in word.split("-") if part}


def concepts(text: str, network_driver: str) -> list[frozenset[str]]:
    """Return the words of a CLI line, each with the synonyms the platform's catalog lists for it.

    A path matches a word when it contains the word or any of its synonyms.
    """
    known = {stem(word): others for word, others in synonyms(network_driver).items()}
    return [frozenset({word, *(stem(synonym) for synonym in known.get(word, ()))}) for word in sorted(words(text))]


def family(path: str) -> str:
    """Return `openconfig` for paths in OpenConfig modules, else `native`."""
    return "openconfig" if path.startswith("openconfig-") else "native"


def keyless(path: str) -> str:
    """Return `path` without list keys, or `path` itself when it does not parse."""
    try:
        return paths.keyless(path)
    except paths.PathError:
        return path


def path_modules(path: str) -> set[str]:
    """Return the modules a canonical path names, or none when it does not parse."""
    try:
        return {segment.module for segment in paths.parse(path) if segment.module}
    except paths.PathError:
        return set()


def defining_module(path: str) -> str:
    """Return the module of a canonical path's last node: the last module the path names, or `""`."""
    try:
        return next((segment.module for segment in reversed(paths.parse(path)) if segment.module), "")
    except paths.PathError:
        return ""


def rule_modules(platform: Platform) -> set[str]:
    """Return the modules the platform's JSON rules use, derived from their paths."""
    return {module for path in platform_paths(platform) for module in path_modules(path)}


def platform_schemas(platform: Platform, user) -> list[YangSchema]:
    """Return the YANG schemas `user` may view of the platform's software versions, newest discovery first."""
    return list(
        YangSchema.objects.restrict(user, "view")
        .filter(software_version__platform=platform)
        .select_related("software_version", "device_type")
        .order_by("-discovered_at")
    )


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


def _name_words(path: str) -> set[str]:
    names = {segment.rpartition(":")[2].split("[", 1)[0] for segment in path.split("/")}
    return {stem(part) for name in names for part in (name, *name.split("-")) if part}


def _description_words(description: str) -> set[str]:
    return {stem(part) for word in WORD.findall(description.lower()) for part in (word, *word.split("-")) if part}


def _score(wanted: list[frozenset[str]], path: str, description: str) -> float:
    """Return the share of the searched words a path covers: 1 per word in a node name, less in the description."""
    names, described = _name_words(path), None
    total = 0.0
    for alternatives in wanted:
        if alternatives & names:
            total += 1
            continue
        if described is None:
            described = _description_words(description)
        if alternatives & described:
            total += DESCRIPTION_WEIGHT
    return total / len(wanted)


def _reviewed_matches(platform: Platform, line_words: set[str], statuses: dict[str, str], used: set[str]) -> dict:
    """Paths of reviewed mappings whose CLI shares words with the search, scored by word overlap plus a bonus."""
    matches: dict[str, PathMatch] = {}
    for mapping in reviewed_mappings(platform.network_driver):
        for line in mapping.cli:
            mapped_words = words(line)
            score = len(line_words & mapped_words) / len(line_words | mapped_words) if mapped_words else 0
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
                    used_module=bool(path_modules(path) & used),
                    module=defining_module(path),
                )
                if path not in matches or match.score > matches[path].score:
                    matches[path] = match
    return matches


def _schema_matches(rows, wanted: list[frozenset[str]], statuses: dict[str, str], used: set[str], known) -> dict:
    """Config paths that cover enough of the search; paths in `known` (already matched) are skipped."""
    matches: dict[str, PathMatch] = {}
    for path, kind, module, description in rows:
        if path in known:
            continue
        score = _score(wanted, path, description)
        if score < MIN_SCHEMA_SCORE:
            continue
        # Prefer paths that end at a searched word, and shorter paths among equals.
        last = stem(path.rpartition("/")[2].rpartition(":")[2])
        if any(last in alternatives for alternatives in wanted):
            score += 0.25
        score -= path.count("/") * 0.01
        matches[path] = PathMatch(
            path=path,
            family=family(path),
            source="schema",
            score=round(score, 3),
            status=statuses.get(path, ""),
            kind=kind,
            description=description,
            used_module=module in used or bool(path_modules(path) & used),
            module=module,
        )
    return matches


class PathFinder:
    """Find paths on one platform for several CLI lines, loading the platform's schemas and paths once."""

    def __init__(self, platform: Platform, user):
        """Load the schemas `user` may view of `platform`, their discovery statuses and the modules its rules use."""
        self.platform = platform
        self.schemas = platform_schemas(platform, user)
        self.statuses = _statuses(self.schemas)
        self.used = rule_modules(platform)
        self._rows: list[tuple[str, str, str, str]] | None = None

    def rows(self) -> list[tuple[str, str, str, str]]:
        """Return `(path, kind, module, description)` of every config path of the schemas, each path once."""
        if self._rows is None:
            rows: dict[str, tuple[str, str, str, str]] = {}
            for row in YangPath.objects.filter(yang_schema__in=self.schemas).values_list(
                "path", "kind", "module", "description"
            ):
                rows.setdefault(row[0], row)
            self._rows = list(rows.values())
        return self._rows

    def find(self, text: str) -> list[PathMatch]:
        """Return ranked candidate paths for a CLI line or keywords."""
        wanted = concepts(text, self.platform.network_driver)
        if not wanted:
            return []
        matches = _reviewed_matches(self.platform, words(text), self.statuses, self.used)
        if self.schemas:
            matches.update(_schema_matches(self.rows(), wanted, self.statuses, self.used, known=matches))
        ranked = sorted(
            matches.values(),
            key=lambda match: (
                not match.used_module,
                -round(match.score, 1),
                not match.verified,
                match.family != "openconfig",
                match.path,
            ),
        )
        return ranked[:MAX_RESULTS]

    def version_statuses(self, path_list: list[str]) -> dict[str, list[tuple[YangSchema, str]]]:
        """Return each path's status on each schema: what discovery read there, else whether the schema has it.

        A path the schema has but discovery did not read is `""` (not read); one it does not have is not in schema.
        """
        wanted = {keyless(path) for path in path_list}
        present = set(
            YangPath.objects.filter(yang_schema__in=self.schemas, path__in=wanted).values_list("yang_schema_id", "path")
        )
        read = {
            yang_schema.pk: {keyless(path): entry.get("status", "") for path, entry in yang_schema.path_status.items()}
            for yang_schema in self.schemas
        }
        result = {}
        for path in path_list:
            key = keyless(path)
            statuses = []
            for yang_schema in self.schemas:
                if key in read[yang_schema.pk]:
                    statuses.append((yang_schema, read[yang_schema.pk][key]))
                elif (yang_schema.pk, key) in present:
                    statuses.append((yang_schema, ""))
                else:
                    statuses.append((yang_schema, PathStatusChoices.NOT_IN_SCHEMA))
            result[path] = statuses
        return result


def find_paths(platform: Platform, text: str, user) -> list[PathMatch]:
    """Return ranked candidate paths on `platform` for a CLI line or keywords, from the schemas `user` may view."""
    return PathFinder(platform, user).find(text)
