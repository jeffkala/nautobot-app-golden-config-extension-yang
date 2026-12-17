"""Structured backups for Golden Config `yang` rules: the `get_yang_config` dispatcher method (ADR-0030)."""

from collections import defaultdict
from collections.abc import Callable

from nautobot.dcim.models import Device
from yang_adapters import normalize, paths

from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.discovery import open_adapter
from nautobot_golden_config_extension_yang.rules import (
    YangRule,
    bound_schema_set,
    default_protocol,
    platform_rules,
)


def collect_yang_config(
    device: Device, rule_paths: list[str], adapter_factory: Callable = open_adapter
) -> dict[str, dict]:
    """Read each rule path from `device` and return `{"config": {path: document}, "failed": {path: reason}}`.

    Paths are grouped by protocol and gNMI origin; each group is one `get_config` against the SchemaSet bound
    to the device's software version for that protocol. Documents are normalized with the rule's options,
    secrets masked, so password hashes never reach the backup repository.

    Raises:
        Exception: The first group's error when no path could be read at all (for example no connection),
            as Golden Config expects of a dispatcher.
    """
    rules = platform_rules(device.platform)
    groups: dict[tuple, list[str]] = defaultdict(list)
    for path in rule_paths:
        rule = rules.get(path)
        if rule is None:
            rule = YangRule(
                path=path, canonical_path=None, protocol=default_protocol(device.platform), gnmi_origin=None
            )
            rules[path] = rule
        groups[rule.protocol, rule.gnmi_origin].append(path)

    config: dict[str, dict] = {}
    failed: dict[str, str] = {}
    errors = []
    for (protocol, origin), group in groups.items():
        try:
            _collect(device, protocol, origin, [rules[path] for path in group], config, failed, adapter_factory)
        # A failed group (connection, RPC, missing schema) is recorded against its paths so the others still
        # get backed up; if nothing could be read, it is raised below.
        except Exception as error:  # pylint: disable=broad-exception-caught
            errors.append(error)
            for path in group:
                failed[path] = f"{protocol}: {error}"
    if errors and not config and len(failed) == len(rule_paths):
        raise errors[0]
    return {"config": config, "failed": failed}


def _canonical_paths(compiled, rules: list[YangRule], failed: dict) -> dict[str, str]:
    """Map each rule's path to its canonical path; paths the schema does not have go to `failed`."""
    canonical = {}
    for rule in rules:
        try:
            path = rule.canonical_path or normalize.restconf_to_canonical(compiled, rule.path)
            normalize.require_in_schema(compiled, path)
            canonical[rule.path] = path
        except paths.PathError as error:
            failed[rule.path] = str(error)
    return canonical


def _collect(  # pylint: disable=too-many-arguments
    device: Device,
    protocol: str,
    origin: str | None,
    rules: list[YangRule],
    config: dict,
    failed: dict,
    adapter_factory: Callable,
) -> None:
    schema_set = bound_schema_set(device, protocol)
    with using_schema(schema_set) as compiled:
        canonical = _canonical_paths(compiled, rules, failed)
    if not canonical:
        return
    requested = sorted(set(canonical.values()))
    # The device read runs outside the schema lock, so devices that share a schema set back up in parallel.
    with adapter_factory(device, protocol, origin) as adapter:
        response = adapter.get_config(requested)
    with using_schema(schema_set) as compiled:
        tree = normalize.response_tree(compiled, response, requested)
        _extract_documents(
            compiled, tree, [rule for rule in rules if rule.path in canonical], canonical, config, failed
        )


def _extract_documents(  # pylint: disable=too-many-arguments
    compiled, tree, rules: list[YangRule], canonical: dict[str, str], config: dict, failed: dict
) -> None:
    """Normalize the reply once per `strip_defaults` setting and cut out each rule's document."""
    normalized = {}
    for rule in rules:
        if rule.strip_defaults not in normalized:
            normalized[rule.strip_defaults] = normalize.normalize_tree(
                compiled, tree, strip_defaults=rule.strip_defaults
            )
        try:
            config[rule.path] = rule.apply(normalize.extract(normalized[rule.strip_defaults], canonical[rule.path]))
        except paths.PathError as error:
            failed[rule.path] = str(error)
