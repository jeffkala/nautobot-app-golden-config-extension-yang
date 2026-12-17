"""Remediation plans for Golden Config `yang` rules (SPEC 10, Phase 3).

A plan holds, per device, the changes that make each non-compliant YANG rule's configuration match its
intended data, grouped into the transactions the adapters apply: one gNMI SetRequest, or one NETCONF
confirmed commit, per protocol and gNMI origin.
"""

import hashlib
from dataclasses import dataclass, field

from django.db.models import QuerySet
from nautobot.dcim.models import Device
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ConfigCompliance
from yang_adapters import normalize, remediation
from yang_adapters.types import Change, SetResult

from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.compliance import normalized_intended
from nautobot_golden_config_extension_yang.discovery import open_adapter
from nautobot_golden_config_extension_yang.rules import YangSetupError, bound_schema_set, default_protocol, yang_rule


@dataclass
class Transaction:
    """Changes one adapter applies together, with the payload a dry run shows."""

    protocol: str
    gnmi_origin: str | None
    features: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    payload: str = ""


@dataclass
class DevicePlan:
    """What remediation would change on one device, and what it cannot remediate."""

    device: Device
    transactions: list[Transaction] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)

    @property
    def payloads(self) -> str:
        """Every transaction's payload, labelled, in push order."""
        return "\n\n".join(
            f"# {transaction.protocol}{f' (origin {transaction.gnmi_origin})' if transaction.gnmi_origin else ''}: "
            f"{', '.join(transaction.features)}\n{transaction.payload}"
            for transaction in self.transactions
        )


def non_compliant_results(device: Device, features: QuerySet | None = None) -> QuerySet:
    """The device's non-compliant Golden Config results for `yang` rules, optionally for some features."""
    results = ConfigCompliance.objects.filter(
        device=device, compliance=False, rule__config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG
    ).select_related("rule__feature", "rule__platform")
    if features is not None:
        results = results.filter(rule__feature__in=features)
    return results.order_by("rule__feature__name")


def plan_device(device: Device, features: QuerySet | None = None) -> DevicePlan:
    """Build the device's remediation plan, with each transaction's dry-run payload, without connecting to it."""
    plan = DevicePlan(device=device)
    groups: dict[tuple[str, str | None], Transaction] = {}
    for result in non_compliant_results(device, features):
        name = result.rule.feature.name
        try:
            settings = yang_rule(result.rule, default_protocol(device.platform))
            if settings.ignore_paths:
                plan.skipped[name] = "the rule ignores paths, which replacing the whole node would remove"
                continue
            with using_schema(bound_schema_set(device, settings.protocol)) as compiled:
                canonical, intended, errors = normalized_intended(compiled, settings, result.intended)
                if errors:
                    plan.skipped[name] = "the intended data is not valid: " + " ".join(errors)
                    continue
                # Payloads are logged and stored for review, so credentials stay out of them.
                leaves = settings.secret_leaves or normalize.DEFAULT_SECRET_LEAVES
                if normalize.mask_secrets(intended, leaves) != intended:
                    plan.skipped[name] = "the intended data holds credentials; configure them on the device directly"
                    continue
                changes = remediation.changes_for(compiled, canonical, intended, result.actual or {})
        except (YangSetupError, ValueError) as error:
            plan.skipped[name] = str(error)
            continue
        if changes:
            transaction = groups.setdefault(
                (settings.protocol, settings.gnmi_origin), Transaction(settings.protocol, settings.gnmi_origin)
            )
            transaction.features.append(name)
            transaction.changes.extend(changes)
    try:
        for transaction in groups.values():
            transaction.payload = _apply(device, transaction, dry_run=True).payload
    except YangSetupError as error:
        for transaction in groups.values():
            for name in transaction.features:
                plan.skipped[name] = str(error)
        return plan
    plan.transactions = list(groups.values())
    return plan


def digest(plans: list[DevicePlan]) -> str:
    """A short fingerprint of every payload, so an approved push applies exactly what the dry run showed."""
    text = "\n".join(f"{plan.device.pk}\n{plan.payloads}" for plan in plans)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _apply(device: Device, transaction: Transaction, dry_run: bool) -> SetResult:
    with using_schema(bound_schema_set(device, transaction.protocol)) as compiled:
        adapter = open_adapter(device, transaction.protocol, transaction.gnmi_origin, compiled=compiled)
        if dry_run:
            # Entering the adapter opens a session (NETCONF); a dry run only renders the payload.
            return adapter.set_config(transaction.changes, dry_run=True)
        with adapter:
            return adapter.set_config(transaction.changes, dry_run=False)


def push(plan: DevicePlan) -> list[SetResult]:
    """Apply each transaction of the plan; the first failure raises and leaves later transactions unapplied."""
    return [_apply(plan.device, transaction, dry_run=False) for transaction in plan.transactions]
