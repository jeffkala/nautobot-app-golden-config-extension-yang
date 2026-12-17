"""Upgrade impact between two YANG schemas, and pre-flight of intended data against a target schema."""

import json
from dataclasses import dataclass, field

from nautobot.dcim.models import Device
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceRule, GoldenConfig
from yang_adapters import normalize, paths, schema

from nautobot_golden_config_extension_yang.catalog import CatalogEntry, catalog_entries
from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.finder import keyless
from nautobot_golden_config_extension_yang.models import YangSchema
from nautobot_golden_config_extension_yang.rules import rule_paths
from nautobot_golden_config_extension_yang.schema_index import schema_index

# Pre-flight compiles each device's intended data against the target; beyond this many devices the page would time
# out, so the report checks the first ones by name and says how many it left out.
MAX_PREFLIGHT_DEVICES = 50


@dataclass
class ControlImpact:
    """How one catalog control's path changes between the two schemas."""

    entry: CatalogEntry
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
    controls: list[ControlImpact]
    new_deviations: dict[str, list[str]]
    conflicting_modules: list[tuple[str, str]]
    affected_rules: list
    preflight: list[DevicePreflight]
    device_count: int = 0

    @property
    def changed_controls(self) -> list[ControlImpact]:
        """Controls whose path changes between the two schemas."""
        return [control for control in self.controls if control.status != "unchanged"]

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


def _control_impact(entry: CatalogEntry, old: dict, new: dict, changes: list[schema.SchemaChange]) -> ControlImpact:
    in_old, in_new = entry.path in old, entry.path in new
    related = [change for change in changes if _under(change.path, entry.path)]
    if not in_old and not in_new:
        return ControlImpact(entry, "unsupported")
    if in_old and not in_new:
        return ControlImpact(entry, "removed", related)
    if in_new and not in_old:
        return ControlImpact(entry, "added", related)
    return ControlImpact(entry, "changed" if related else "unchanged", related)


def module_differences(source: YangSchema, target: YangSchema) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """Return the deviations new in `target`, and in-scope modules whose revision is unchanged but whose source differs."""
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


def _affected_rules(source: YangSchema, changed_paths: list[str], user) -> list:
    """Return the JSON rules on the source's platform whose path is above or below a changed path."""
    rules = (
        ComplianceRule.objects.restrict(user, "view")
        .filter(platform=source.software_version.platform_id, config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON)
        .select_related("feature", "platform")
    )
    affected = []
    for rule in rules:
        rule_keyless = [keyless(path) for path in rule_paths(rule)]
        if any(_under(changed, path) or _under(path, changed) for path in rule_keyless for changed in changed_paths):
            affected.append(rule)
    return affected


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
    """Compare the catalog's paths, deviations and module sources of two schemas, and pre-flight the source's devices.

    Rules, devices and intended data are limited to what `user` may view; pre-flight checks at most
    `MAX_PREFLIGHT_DEVICES` devices.
    """
    entries = catalog_entries(source.software_version.platform.network_driver)
    prefixes = [entry.path for entry in entries]
    old = {path: info for path, info in schema_index(source).items() if any(_under(path, p) for p in prefixes)}
    new = {path: info for path, info in schema_index(target).items() if any(_under(path, p) for p in prefixes)}
    changes = schema.compare(old, new)
    new_deviations, conflicting = module_differences(source, target)
    devices = Device.objects.restrict(user, "view").filter(software_version=source.software_version_id)
    checked = list(devices.only("pk", "name").order_by("name")[:MAX_PREFLIGHT_DEVICES])
    return UpgradeImpact(
        source=source,
        target=target,
        controls=[_control_impact(entry, old, new, changes) for entry in entries],
        new_deviations=new_deviations,
        conflicting_modules=conflicting,
        affected_rules=_affected_rules(source, [change.path for change in changes], user),
        preflight=preflight(checked, target, user),
        device_count=devices.count(),
    )
