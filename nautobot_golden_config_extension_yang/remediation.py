"""Remediation for YANG rules through Golden Config's custom remediation and config plans (ADR-0045).

`get_custom_remediation` writes the changes that make a non-compliant result match its intended data as plan
text: one JSON change per line (`{"operation", "path", "data"}`), and `#` lines for paths it cannot remediate.
Golden Config's "Generate Config Plans" job collects that text into a config plan, and "Deploy Config Plans",
which refuses unapproved plans, hands the approved text to the dispatcher's `merge_config`, which calls `push`.
"""

import json
from dataclasses import asdict

from nautobot.dcim.models import Device
from yang_adapters import normalize, paths, remediation
from yang_adapters.types import CanonicalPath, Change, SetResult

from nautobot_golden_config_extension_yang.backup import check_paths
from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.compliance import normalized_intended
from nautobot_golden_config_extension_yang.discovery import open_adapter
from nautobot_golden_config_extension_yang.rules import (
    YangSetupError,
    device_protocol,
    device_schema,
    is_yang_rule,
    rule_paths,
)

OPERATIONS = ("update", "replace", "delete")


class PlanError(ValueError):
    """Raised when config plan text is not a list of valid changes for the device."""


def get_custom_remediation(obj) -> str:
    """Return the plan text for one non-compliant `ConfigCompliance` of a YANG rule; other rules get none."""
    if not is_yang_rule(obj.rule):
        return ""
    device = obj.device
    lines = []
    try:
        yang_schema = device_schema(device)
        with using_schema(yang_schema) as compiled:
            errors = check_paths(compiled, device, yang_schema, rule_paths(obj.rule))
            if errors:
                return "\n".join(f"# Not remediated: {error}" for error in errors)
            for path in rule_paths(obj.rule):
                lines.extend(_path_lines(compiled, path, (obj.intended or {}).get(path), (obj.actual or {}).get(path)))
    except (YangSetupError, paths.PathError) as error:
        return f"# Not remediated: {error}"
    return "\n".join(lines)


def _path_lines(compiled, path: str, intended: dict | None, actual: dict | None) -> list[str]:
    intended, errors = normalized_intended(compiled, path, intended)
    if errors:
        return [f"# Not remediated: the intended data for `{path}` is not valid. " + " ".join(errors)]
    # Plans are stored and logged for review, so credentials stay out of them.
    if normalize.mask_secrets(intended) != intended:
        return [f"# Not remediated: the intended data for `{path}` holds credentials; configure them directly."]
    try:
        changes = remediation.changes_for(compiled, path, intended, actual or {})
    except remediation.RemediationError as error:
        return [f"# Not remediated: {error}"]
    return [json.dumps(asdict(change), sort_keys=True) for change in changes]


def parse_plan(text: str) -> list[Change]:
    """Parse config plan text into changes; blank and `#` lines are skipped.

    Raises:
        PlanError: When a line is not a change object.
    """
    changes = []
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            item = json.loads(line)
            if item.get("operation") not in OPERATIONS or not isinstance(item.get("path"), str):
                raise ValueError("needs an `operation` (update, replace or delete) and a `path`")
            data = item.get("data")
            if item["operation"] != "delete" and not isinstance(data, dict):
                raise ValueError(f"a {item['operation']} needs `data`")
        except (ValueError, AttributeError) as error:
            raise PlanError(f"Line {number} of the config plan is not a change: {error}.") from error
        changes.append(Change(operation=item["operation"], path=CanonicalPath(item["path"]), data=data))
    return changes


def validate_plan(compiled, changes: list[Change]) -> list[str]:
    """Return readable errors for changes outside the schema, with invalid data, or holding masked secrets."""
    errors = []
    for change in changes:
        try:
            normalize.require_in_schema(compiled, change.path)
        except paths.PathError as error:
            errors.append(str(error))
            continue
        if change.data is not None:
            if normalize.mask_secrets(change.data) != change.data or normalize.MASKED_VALUE in json.dumps(change.data):
                errors.append(f"The change to `{change.path}` holds credentials, which plans do not push.")
            invalid = normalize.validate_document(compiled, change.data, change.path)
            errors.extend(f"`{change.path}`: {error}" for error in invalid)
    return errors


def push(device: Device, changes: list[Change], adapter_factory=open_adapter) -> list[SetResult]:
    """Validate `changes` against the device's schema and apply them.

    gNMI applies one SetRequest per origin; NETCONF and RESTCONF apply all changes in one transaction.

    Raises:
        PlanError: When a change is not valid for the device's schema.
    """
    yang_schema = device_schema(device)
    protocol = device_protocol(device, yang_schema)
    groups: dict[str | None, list[Change]] = {}
    for change in changes:
        origin = paths.default_gnmi_origin(change.path) if protocol == "gnmi" else None
        groups.setdefault(origin, []).append(change)
    results = []
    with using_schema(yang_schema) as compiled:
        errors = validate_plan(compiled, changes)
        if errors:
            raise PlanError(" ".join(errors))
        for group in groups.values():
            with adapter_factory(device, protocol, compiled=compiled) as adapter:
                results.append(adapter.set_config(group, dry_run=False))
    return results
