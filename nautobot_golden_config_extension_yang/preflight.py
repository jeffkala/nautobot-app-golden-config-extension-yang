"""Pre-flight: validate Golden Config intended data against a release's SchemaSet (SPEC 6.2)."""

import json
from dataclasses import dataclass, field

from yang_adapters.schema import CompiledSchema


@dataclass
class PreflightResult:
    """Top-level members of the intended data: validated, out of scope, and errors per member."""

    validated: list[str] = field(default_factory=list)
    out_of_scope: list[str] = field(default_factory=list)
    errors: dict[str, list[str]] = field(default_factory=dict)


def preflight(intended: str, compiled: CompiledSchema) -> PreflightResult:
    """Validate each top-level member of RFC 7951 JSON `intended` whose module `compiled` implements.

    Members of other modules are out of scope: the SchemaSet compiles only the catalog's modules, so they are
    reported rather than failed. Raises `ValueError` when `intended` is not a JSON object.
    """
    data = json.loads(intended)
    if not isinstance(data, dict):
        raise ValueError("Intended data is not a JSON object.")
    result = PreflightResult()
    for member in sorted(data):
        module = member.split(":", 1)[0] if ":" in member else None
        if module not in compiled.implemented:
            result.out_of_scope.append(member)
            continue
        result.validated.append(member)
        errors = compiled.validate({member: data[member]})
        if errors:
            result.errors[member] = errors
    return result
