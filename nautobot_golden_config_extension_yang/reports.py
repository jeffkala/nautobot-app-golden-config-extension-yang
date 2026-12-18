"""Upgrade impact between two YANG schemas, and pre-flight of intended data against a target schema (ADR-0048)."""

import json
from dataclasses import dataclass, field

from nautobot.dcim.models import Device
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceRule, GoldenConfig
from yang_adapters import normalize, paths, schema

from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.finder import path_modules
from nautobot_golden_config_extension_yang.models import YangSchema
from nautobot_golden_config_extension_yang.rules import rule_paths

# Pre-flight compiles each device's intended data against the target; beyond this many devices the page would time
# out, so the report checks the first ones by name and says how many it left out.
MAX_PREFLIGHT_DEVICES = 50
# A new release can add hundreds of paths to a module the rules use; the report lists the first ones by path.
MAX_MODULE_CHANGES = 200


@dataclass
class RulePathImpact:
    """How one path the platform's rules check changes between the two schemas."""

    path: str  # Without list keys.
    rules: list
    status: str  # "unchanged" | "removed" | "added" | "changed" | "unsupported"
    changes: list[schema.SchemaChange] = field(default_factory=list)


@dataclass
class DevicePreflight:
    """Pre-flight of one device's intended data against the target schema."""

    device: Device
    errors: list[str] = field(default_factory=list)
    no_intended: bool = False


@dataclass
class UpgradeImpact:  # pylint: disable=too-many-instance-attributes
    """Everything an operator should review before moving devices from `source` to `target`."""

    source: YangSchema
    target: YangSchema
    rule_paths: list[RulePathImpact]
    module_changes: list[schema.SchemaChange]
    module_change_count: int
    new_deviations: dict[str, list[str]]
    conflicting_modules: list[tuple[str, str]]
    preflight: list[DevicePreflight]
    device_count: int = 0

    @property
    def changed_rule_paths(self) -> list[RulePathImpact]:
        """Rule paths that change between the two schemas."""
        return [entry for entry in self.rule_paths if entry.status != "unchanged"]

    @property
    def affected_rules(self) -> list:
        """The rules that check a changed path, each once."""
        rules = {}
        for entry in self.changed_rule_paths:
            for rule in entry.rules:
                rules.setdefault(rule.pk, rule)
        return list(rules.values())

    @property
    def module_changes_capped(self) -> bool:
        """Whether more paths changed in the rules' modules than the report lists."""
        return self.module_change_count > len(self.module_changes)

    @property
    def preflight_capped(self) -> bool:
        """Whether more devices run the source version than pre-flight checked."""
        return self.device_count > len(self.preflight)

    @property
    def failing_devices(self) -> list[DevicePreflight]:
        """Devices whose intended data does not validate against the target."""
        return [result for result in self.preflight if result.errors]


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _rule_path_impact(path: str, rules: list, old: dict, new: dict, changes) -> RulePathImpact:
    in_old, in_new = path in old, path in new
    related = [change for change in changes if _under(change.path, path)]
    if not in_old and not in_new:
        return RulePathImpact(path, rules, "unsupported")
    if in_old and not in_new:
        return RulePathImpact(path, rules, "removed", related)
    if in_new and not in_old:
        return RulePathImpact(path, rules, "added", related)
    return RulePathImpact(path, rules, "changed" if related else "unchanged", related)


def _rules_by_path(source: YangSchema, user) -> dict[str, list]:
    """Map each path the platform's JSON rules check (without list keys) to those rules; malformed paths are skipped."""
    rules = (
        ComplianceRule.objects.restrict(user, "view")
        .filter(platform=source.software_version.platform_id, config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON)
        .select_related("feature", "platform")
        .order_by("feature__name")
    )
    by_path: dict[str, list] = {}
    for rule in rules:
        for path in rule_paths(rule):
            try:
                key = paths.keyless(path)
            except paths.PathError:
                continue
            by_path.setdefault(key, [])
            if rule not in by_path[key]:
                by_path[key].append(rule)
    return dict(sorted(by_path.items()))


def module_differences(source: YangSchema, target: YangSchema) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """Return the deviations new in `target`, and modules whose revision is unchanged but whose source differs."""
    old = {entry["name"]: entry for entry in source.modules}
    new = {entry["name"]: entry for entry in target.modules}
    new_deviations = {}
    for name, entry in new.items():
        added = set(entry.get("deviations", ())) - set(old.get(name, {}).get("deviations", ()))
        if name in old and added:
            new_deviations[name] = sorted(added)
    conflicting = [
        (name, entry["revision"])
        for name, entry in sorted(new.items())
        if "sha256" in entry
        and "sha256" in old.get(name, {})
        and entry["revision"] == old[name]["revision"]
        and entry["sha256"] != old[name]["sha256"]
    ]
    return new_deviations, conflicting


def preflight(devices, target: YangSchema, user) -> list[DevicePreflight]:
    """Validate each device's last intended configuration against `target`, path by path."""
    intended = dict(
        GoldenConfig.objects.restrict(user, "view")
        .filter(device__in=[device.pk for device in devices])
        .values_list("device_id", "intended_config")
    )
    results = []
    with using_schema(target) as compiled:
        for device in devices:
            result = DevicePreflight(device)
            text = intended.get(device.pk)
            if not text:
                result.no_intended = True
            else:
                try:
                    document = json.loads(text)
                except ValueError:
                    result.errors.append("The intended configuration is not JSON.")
                    document = {}
                for path, value in sorted(document.items()):
                    try:
                        normalize.require_in_schema(compiled, path)
                    except paths.PathError:
                        result.errors.append(f"`{path}` is not in {target}.")
                        continue
                    result.errors.extend(
                        f"`{path}`: {error}" for error in normalize.validate_document(compiled, value, path)
                    )
            results.append(result)
    return results


def upgrade_impact(source: YangSchema, target: YangSchema, user) -> UpgradeImpact:
    """Compare two schemas for an upgrade, and pre-flight the source's devices against the target.

    The report covers the rule paths, other changes in the rules' modules, new deviations and same-revision source
    changes. Rules, devices and intended data are limited to what `user` may view; pre-flight checks at most
    `MAX_PREFLIGHT_DEVICES` devices.
    """
    old, new = source.path_index(), target.path_index()
    changes = schema.compare(old, new)
    by_path = _rules_by_path(source, user)
    rule_path_list = list(by_path)
    used = {module for path in rule_path_list for module in path_modules(path)}
    module_changes = [
        change
        for change in changes
        if not any(_under(change.path, path) for path in rule_path_list) and path_modules(change.path) & used
    ]
    new_deviations, conflicting = module_differences(source, target)
    devices = Device.objects.restrict(user, "view").filter(software_version=source.software_version_id)
    checked = list(devices.only("pk", "name").order_by("name")[:MAX_PREFLIGHT_DEVICES])
    return UpgradeImpact(
        source=source,
        target=target,
        rule_paths=[_rule_path_impact(path, rules, old, new, changes) for path, rules in by_path.items()],
        module_changes=module_changes[:MAX_MODULE_CHANGES],
        module_change_count=len(module_changes),
        new_deviations=new_deviations,
        conflicting_modules=conflicting,
        preflight=preflight(checked, target, user),
        device_count=devices.count(),
    )
