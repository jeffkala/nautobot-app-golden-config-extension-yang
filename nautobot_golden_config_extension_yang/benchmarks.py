"""Turn imported benchmark rules into a draft control catalog for lab mapping and review."""

import yaml
from django.utils.text import slugify
from yang_adapters.benchmark import CONFIG, BenchmarkRule

DRAFT_HEADER = """\
# Draft control catalog imported from {source}. Review every entry before mapping:
# - `controls` are rules classified as configuration. Write the platform CLI that remediates each one in `cli`,
#   or replace `cli` with `na: "<reason>"` when the control does not apply to the platform, then run
#   `invoke lab-map-controls` to record the YANG paths the CLI changes.
# - `not_automatable` are operational-state and manual rules; move one to `controls` if the suggested
#   classification is wrong.
"""


def _entry(rule: BenchmarkRule) -> dict:
    return {
        "id": slugify(rule.stig_id or rule.rule_id),
        "title": rule.title,
        "severity": rule.severity,
        "source": {"rule_id": rule.rule_id, "stig_id": rule.stig_id},
        "check": rule.check,
        "remediation": rule.fix,
    }


def draft_catalog(rules: list[BenchmarkRule], source: str) -> str:
    """YAML in the lab mapping catalog's format (`lab/mapping/controls.yml`), with a review header."""
    controls = [{**_entry(rule), "cli": []} for rule in rules if rule.classification == CONFIG]
    not_automatable = [
        {**_entry(rule), "classification": rule.classification} for rule in rules if rule.classification != CONFIG
    ]
    body = yaml.safe_dump(
        {"controls": controls, "not_automatable": not_automatable}, sort_keys=False, allow_unicode=True, width=120
    )
    return DRAFT_HEADER.format(source=source) + "---\n" + body
