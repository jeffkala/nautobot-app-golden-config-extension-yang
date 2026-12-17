"""Upgrade impact between two SchemaSets, scoped to the control catalog (SPEC 6.2, MH-7)."""

from dataclasses import dataclass, field

from nautobot.dcim.models import Device
from yang_adapters import schema

from nautobot_golden_config_extension_yang.catalog import CatalogEntry, catalog_entries
from nautobot_golden_config_extension_yang.choices import AdoptionStatusChoices
from nautobot_golden_config_extension_yang.models import SchemaSet, YangRuleExtension, restconf_tail
from nautobot_golden_config_extension_yang.schema_index import schema_index


@dataclass
class ControlImpact:
    """How one catalog control's path changes between the two SchemaSets."""

    entry: CatalogEntry
    status: str  # "unchanged" | "removed" | "added" | "changed" | "unsupported"
    changes: list[schema.SchemaChange] = field(default_factory=list)


@dataclass
class UpgradeImpact:  # pylint: disable=too-many-instance-attributes
    """Everything an operator should review before moving devices from `source` to `target`."""

    source: SchemaSet
    target: SchemaSet
    controls: list[ControlImpact]
    new_deviations: dict[str, list[str]]
    conflicting_modules: list[tuple[str, str]]
    needs_review: list
    affected_rules: list[YangRuleExtension]
    devices_on_source: int

    @property
    def changed_controls(self) -> list[ControlImpact]:
        """Controls whose path changes between the two sets."""
        return [control for control in self.controls if control.status != "unchanged"]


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


def _members(schema_set: SchemaSet) -> dict[str, object]:
    return {member.module.name: member for member in schema_set.members.filter(in_scope=True).select_related("module")}


def _module_differences(source: SchemaSet, target: SchemaSet) -> tuple[dict[str, list[str]], list[tuple[str, str]]]:
    """Deviations new in `target`, and modules whose revision is unchanged but whose source differs (MH-7)."""
    old_members, new_members = _members(source), _members(target)
    new_deviations = {
        name: sorted(set(member.deviations) - set(old_members[name].deviations))
        for name, member in new_members.items()
        if name in old_members and set(member.deviations) - set(old_members[name].deviations)
    }
    conflicting = [
        (name, member.module.revision)
        for name, member in sorted(new_members.items())
        if name in old_members
        and member.module.revision == old_members[name].module.revision
        and member.module.sha256 != old_members[name].module.sha256
    ]
    return new_deviations, conflicting


def _affected_rules(source: SchemaSet, changed_paths: list[str]) -> list[YangRuleExtension]:
    """Rules on the source's platforms whose path is above or below a changed path."""
    platforms = source.bindings.values_list("software_version__platform", flat=True)
    rules = YangRuleExtension.objects.filter(compliance_rule__platform__in=platforms).select_related(
        "compliance_rule__feature", "compliance_rule__platform"
    )
    affected = []
    for rule in rules:
        # Without a stored canonical path, the rule's RESTCONF path below the root is the same path for keyless nodes.
        rule_path = rule.canonical_path or restconf_tail(rule.compliance_rule.match_config)
        if any(_under(path, rule_path) or _under(rule_path, path) for path in changed_paths):
            affected.append(rule)
    return affected


def upgrade_impact(source: SchemaSet, target: SchemaSet, network_driver: str) -> UpgradeImpact:
    """Compare the catalog's paths, deviations and module sources of two SchemaSets."""
    entries = catalog_entries(network_driver)
    prefixes = [entry.path for entry in entries]
    old = {path: info for path, info in schema_index(source).items() if any(_under(path, p) for p in prefixes)}
    new = {path: info for path, info in schema_index(target).items() if any(_under(path, p) for p in prefixes)}
    changes = schema.compare(old, new)

    new_deviations, conflicting = _module_differences(source, target)

    return UpgradeImpact(
        source=source,
        target=target,
        controls=[_control_impact(entry, old, new, changes) for entry in entries],
        new_deviations=new_deviations,
        conflicting_modules=conflicting,
        needs_review=list(target.adoptions.filter(status=AdoptionStatusChoices.NEEDS_REVIEW).select_related("module")),
        affected_rules=_affected_rules(source, [change.path for change in changes]),
        devices_on_source=Device.objects.filter(
            software_version__in=source.bindings.values_list("software_version", flat=True)
        ).count(),
    )
