"""Control packs: Golden Config features and `yang` rules for every catalog control of a platform (Phase 1.5)."""

from dataclasses import dataclass, field

from nautobot.dcim.models import Platform
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule
from yang_adapters import normalize

from nautobot_golden_config_extension_yang.catalog import catalog_entries, coverage
from nautobot_golden_config_extension_yang.models import YangRuleExtension


@dataclass
class PackResult:
    """What importing a pack did, per control id."""

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    not_enforced: dict[str, str] = field(default_factory=dict)


def import_control_pack(platform: Platform, *, overwrite: bool = False) -> PackResult:
    """Create a ComplianceFeature, a `yang` ComplianceRule and its YangRuleExtension per mapped catalog control.

    A control whose rule already targets another path is left alone unless `overwrite`. A control whose rule has
    another config type (for example CLI) is always left alone. Controls that are not applicable or need CLI are
    listed in `not_enforced`.
    """
    result = PackResult()
    for row in coverage(platform.network_driver):
        if row.status not in {"openconfig", "native"}:
            result.not_enforced[row.control] = row.detail or row.status
    for entry in catalog_entries(platform.network_driver):
        match_config = normalize.canonical_to_restconf(entry.compliance_path)
        feature = ComplianceFeature.objects.filter(slug=entry.control).first()
        if feature is None:
            feature = ComplianceFeature(name=entry.control, slug=entry.control, description=entry.title)
            feature.validated_save()
        rule = ComplianceRule.objects.filter(feature=feature, platform=platform).first()
        if rule is not None and rule.config_type != ComplianceRuleConfigTypeChoice.TYPE_YANG:
            result.skipped[entry.control] = f"already has a {rule.get_config_type_display()} rule"
            continue
        if rule is not None and rule.match_config.strip() == match_config:
            outcome = result.unchanged
        elif rule is not None and not overwrite:
            result.skipped[entry.control] = f"its rule uses `{rule.match_config.strip()}`"
            continue
        else:
            outcome = result.created if rule is None else result.updated
            rule = rule or ComplianceRule(feature=feature, platform=platform)
            rule.config_type = ComplianceRuleConfigTypeChoice.TYPE_YANG
            rule.match_config = match_config
            rule.description = entry.title
            rule.config_ordered = False
            rule.custom_compliance = True
            rule.validated_save()
        if not rule.custom_compliance:
            rule.custom_compliance = True
            rule.validated_save()
        extension = YangRuleExtension.objects.filter(compliance_rule=rule).first() or YangRuleExtension(
            compliance_rule=rule
        )
        if extension.canonical_path != entry.compliance_path:
            extension.canonical_path = entry.compliance_path
            extension.validated_save()
        outcome.append(entry.control)
    return result
