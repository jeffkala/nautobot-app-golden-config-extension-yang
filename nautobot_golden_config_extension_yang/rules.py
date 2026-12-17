"""YANG compliance rules as backups and compliance use them: GC's `yang` rules plus this app's settings."""

from dataclasses import dataclass

from django.db.models import Q
from nautobot.dcim.models import Device, Platform
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from yang_adapters import normalize, paths

from nautobot_golden_config_extension_yang.catalog import catalog_paths
from nautobot_golden_config_extension_yang.models import (
    SchemaBinding,
    SchemaSet,
    YangPlatformSetting,
    YangRuleExtension,
    restconf_tail,
)

# Golden Config's models module imports this app's custom compliance function, which imports this module, while
# those models are still loading. So the functions here import `ComplianceRule` when they run, not at module load.


class YangSetupError(LookupError):
    """Raised when a device has no schema to back up or check its YANG rules with."""


@dataclass(frozen=True)
class YangRule:  # pylint: disable=too-many-instance-attributes
    """One GC `yang` rule with the app's settings for it."""

    path: str  # The rule's path as Golden Config uses it (`match_config`).
    canonical_path: str | None  # From the extension; otherwise derived from `path` with the schema.
    protocol: str
    gnmi_origin: str | None
    strip_defaults: bool = True
    secret_leaves: frozenset[str] | None = normalize.DEFAULT_SECRET_LEAVES  # `None` turns masking off.
    ignore_paths: tuple[str, ...] = ()

    def apply(self, document: dict) -> dict:
        """Apply the rule's secret masking and ignored paths to a normalized document."""
        if self.secret_leaves is not None:
            document = normalize.mask_secrets(document, self.secret_leaves)
        return normalize.drop_paths(document, self.ignore_paths)


def default_protocol(platform: Platform) -> str:
    """The platform's protocol for YANG rules, set by discovery (MH-8).

    Raises:
        YangSetupError: When discovery has not run for the platform.
    """
    setting = YangPlatformSetting.objects.filter(platform=platform).first()
    if setting is None:
        raise YangSetupError(f"{platform} has no YANG protocol yet. Run Discover YANG Schemas for its devices.")
    return setting.default_protocol


def yang_rule(rule, protocol: str) -> YangRule:
    """Build the `YangRule` for a GC compliance rule; `protocol` is the platform default."""
    path = rule.match_config.strip()
    extension = YangRuleExtension.objects.filter(compliance_rule=rule).first()
    if extension is None:
        return YangRule(path=path, canonical_path=None, protocol=protocol, gnmi_origin=None)
    options = extension.normalize_options or {}
    secret_leaves = None
    if options.get("mask_secrets", True):
        secret_leaves = frozenset(options.get("secret_leaves") or normalize.DEFAULT_SECRET_LEAVES)
    return YangRule(
        path=path,
        canonical_path=extension.canonical_path or None,
        protocol=extension.protocol or protocol,
        gnmi_origin=extension.gnmi_origin or None,
        strip_defaults=options.get("strip_defaults", True),
        secret_leaves=secret_leaves,
        ignore_paths=tuple(extension.ignore_paths or ()),
    )


def platform_rules(platform: Platform) -> dict[str, YangRule]:
    """Every `yang` rule of the platform, keyed by path."""
    # Imported at call time to break the Golden Config import cycle described at the top of this module.
    from nautobot_golden_config.models import ComplianceRule  # pylint: disable=import-outside-toplevel

    rules = ComplianceRule.objects.filter(platform=platform, config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG)
    if not rules.exists():
        return {}
    protocol = default_protocol(platform)
    return {rule.match_config.strip(): yang_rule(rule, protocol) for rule in rules}


def scope_paths(network_driver: str) -> list[str]:
    """The paths discovery fetches and compiles modules for: the catalog's and those of the driver's `yang` rules.

    A rule on a path outside the catalog brings its module into scope on the next discovery (SPEC 6.0).
    """
    # Imported at call time to break the Golden Config import cycle described at the top of this module.
    from nautobot_golden_config.models import ComplianceRule  # pylint: disable=import-outside-toplevel

    scope = list(catalog_paths(network_driver))
    rules = ComplianceRule.objects.filter(
        platform__network_driver=network_driver, config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG
    ).select_related("yang_extension")
    for rule in rules:
        extension = getattr(rule, "yang_extension", None)
        if extension and extension.canonical_path:
            path = paths.keyless(extension.canonical_path)
        else:
            # RESTCONF percent-encodes `/` in key values, so dropping each `=keys` part leaves the schema path.
            path = "/".join(segment.split("=", 1)[0] for segment in restconf_tail(rule.match_config).split("/"))
        if path and path not in scope:
            scope.append(path)
    return scope


def bound_schema_set(device: Device, protocol: str) -> SchemaSet:
    """The SchemaSet bound to the device's software version for `protocol`; a device type binding wins.

    Raises:
        YangSetupError: When the software version has no binding for the protocol.
    """
    bindings = (
        SchemaBinding.objects.filter(software_version_id=device.software_version_id, protocol=protocol)
        .filter(Q(device_type=device.device_type) | Q(device_type__isnull=True))
        .select_related("schema_set")
    )
    # At most two: one for the device type and one for any device type.
    binding = min(bindings, key=lambda binding: binding.device_type_id is None, default=None)
    if binding is None:
        raise YangSetupError(
            f"{device.software_version or 'No software version'} has no {protocol} schema set for {device}. "
            "Run Discover YANG Schemas for it."
        )
    return binding.schema_set
