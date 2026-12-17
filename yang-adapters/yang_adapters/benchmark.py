"""Read benchmark rules from a DISA STIG XCCDF file (SPEC 10, Phase 1.5 step 1).

Each rule becomes an id, title, severity, CLI audit check and CLI remediation, with a suggested
classification a reviewer confirms: `config` (automatable), `state` (operational) or `manual` (policy).
"""

import re
from dataclasses import dataclass

from lxml import etree

from yang_adapters import xmlsafe

CONFIG = "config"
STATE = "state"
MANUAL = "manual"

# Wording STIG checks use for organizational or documentation review, and for operational state.
_MANUAL_HINTS = re.compile(r"\b(interview|documentation|documented|ISSO|ISSM|SSP|site security plan|policy)\b", re.I)
_STATE_HINTS = re.compile(r"\bshow (?!run|running-config|startup-config|configuration|config)\S+", re.I)
_CONFIG_HINTS = re.compile(r"\b(configuration|configured|running-config|show run)\b", re.I)


@dataclass(frozen=True)
class BenchmarkRule:
    """One benchmark rule as imported, before mapping."""

    rule_id: str
    stig_id: str
    title: str
    severity: str
    check: str
    fix: str
    classification: str


def _local(tag: str) -> str:
    return tag.rpartition("}")[2]


def _child_text(element, name: str) -> str:
    for child in element.iter():
        if isinstance(child.tag, str) and _local(child.tag) == name:
            return " ".join((child.text or "").split()) if name == "title" else (child.text or "").strip()
    return ""


def classify(check: str, fix: str) -> str:
    """Suggest a classification from the check and fix wording; a reviewer confirms it."""
    if not fix or (_MANUAL_HINTS.search(check) and not _CONFIG_HINTS.search(check)):
        return MANUAL
    if _STATE_HINTS.search(check) and not _CONFIG_HINTS.search(check):
        return STATE
    return CONFIG


def parse_xccdf(xml: str | bytes) -> list[BenchmarkRule]:
    """Return the rules of an XCCDF benchmark, in document order.

    XCCDF 1.1 and 1.2 are both read: elements are matched by local name. Raises `ValueError` for a file
    that is not well-formed XML or not a benchmark.
    """
    try:
        root = xmlsafe.fromstring(xml)
    except etree.XMLSyntaxError as error:
        raise ValueError(f"Not well-formed XML: {error}") from error
    if _local(root.tag) != "Benchmark":
        raise ValueError(f"Expected an XCCDF Benchmark document, got `{_local(root.tag)}`.")
    rules = []
    for rule in root.iter():
        if not isinstance(rule.tag, str) or _local(rule.tag) != "Rule":
            continue
        check = _child_text(rule, "check-content")
        fix = _child_text(rule, "fixtext")
        rules.append(
            BenchmarkRule(
                rule_id=rule.get("id", ""),
                stig_id=_child_text(rule, "version"),
                title=_child_text(rule, "title"),
                severity=rule.get("severity", "unknown"),
                check=check,
                fix=fix,
                classification=classify(check, fix),
            )
        )
    return rules
