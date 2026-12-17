"""Which Golden Config rules are YANG rules, their paths, and the schema and protocol a device uses for them.

A platform is a YANG platform when Golden Config's `custom_dispatcher` setting maps its network driver to one
of this app's dispatchers (ADR-0043). Every JSON rule on a YANG platform is a YANG rule, and each line of its
`match_config` is a canonical path.

Golden Config's models module imports this app's custom compliance function, which imports this module, while
those models are still loading. So the functions here import `ComplianceRule` when they run, not at module load.
"""

from django.conf import settings
from django.db.models import Q
from django.utils.module_loading import import_string
from nautobot.dcim.models import Device, Platform
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice

from nautobot_golden_config_extension_yang.catalog import catalog_paths
from nautobot_golden_config_extension_yang.choices import ProtocolChoices
from nautobot_golden_config_extension_yang.models import YangSchema

APP_CONTEXT_KEY = "nautobot_golden_config_extension_yang"


class YangSetupError(LookupError):
    """Raised when a device has no schema, or no usable protocol, for its YANG rules."""


def is_yang_driver(network_driver: str) -> bool:
    """Return whether Golden Config's `custom_dispatcher` maps `network_driver` to a dispatcher of this app."""
    dispatchers = settings.PLUGINS_CONFIG.get("nautobot_golden_config", {}).get("custom_dispatcher") or {}
    dotted_path = dispatchers.get(network_driver)
    return bool(dotted_path) and getattr(import_string(dotted_path), "yang_dispatcher", False)


def is_yang_platform(platform: Platform | None) -> bool:
    """Return whether the platform's rules are YANG rules."""
    return platform is not None and bool(platform.network_driver) and is_yang_driver(platform.network_driver)


def is_yang_rule(rule) -> bool:
    """Return whether a Golden Config `ComplianceRule` is a YANG rule: a JSON rule on a YANG platform."""
    return rule.config_type == ComplianceRuleConfigTypeChoice.TYPE_JSON and is_yang_platform(rule.platform)


def rule_paths(rule) -> list[str]:
    """Return the canonical paths a rule checks: each non-empty line of its `match_config`."""
    return [line.strip() for line in (rule.match_config or "").splitlines() if line.strip()]


def platform_paths(platform: Platform) -> list[str]:
    """Return every path the platform's JSON rules check, sorted and without repeats."""
    # Imported at call time to break the Golden Config import cycle described in the module docstring.
    from nautobot_golden_config.models import ComplianceRule  # pylint: disable=import-outside-toplevel

    rules = ComplianceRule.objects.filter(platform=platform, config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON)
    return sorted({path for rule in rules for path in rule_paths(rule)})


def scope_paths(platform: Platform) -> list[str]:
    """Return the paths discovery brings into scope for a platform: the catalog's paths plus its rules' paths."""
    return sorted(set(catalog_paths(platform.network_driver)) | set(platform_paths(platform)))


def device_schema(device: Device) -> YangSchema:
    """Return the schema of the device's software version: the one for its device type if there is one, else the general one.

    Raises:
        YangSetupError: When discovery has not stored a schema for the device's software version.
    """
    if device.software_version_id is None:
        raise YangSetupError(f"{device} has no software version, so it has no YANG schema.")
    schemas = list(
        YangSchema.objects.filter(software_version=device.software_version_id).filter(
            Q(device_type=device.device_type_id) | Q(device_type__isnull=True)
        )
    )
    for schema in schemas:
        if schema.device_type_id is not None:
            return schema
    if schemas:
        return schemas[0]
    raise YangSetupError(
        f"{device.software_version} has no YANG schema yet. Run the Discover YANG Schemas job for one of its devices."
    )


def device_protocol(device: Device, schema: YangSchema) -> str:
    """Return the protocol for the device: its config context override, else the one discovery chose.

    Raises:
        YangSetupError: When the override names a protocol this app does not support.
    """
    override = (device.get_config_context().get(APP_CONTEXT_KEY) or {}).get("protocol")
    if not override:
        return schema.protocol
    if override not in ProtocolChoices.values():
        raise YangSetupError(
            f"Config context of {device} sets YANG protocol `{override}`; use one of "
            f"{', '.join(ProtocolChoices.values())}."
        )
    return override
