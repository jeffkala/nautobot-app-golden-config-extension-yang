"""YANG backups: one JSON document per device, keyed by rule path, for Golden Config's backup job (ADR-0043).

Golden Config's JSON rules select top-level keys of the backup by `match_config`, so each key is a canonical
path and its value is the normalized RESTCONF-shaped document for that path (`{}` when the device has nothing
there). Secrets are masked before the document leaves this module, so they never reach the backup repository.

A path the device's software version does not have is left out, so the rest of the device is still checked; the
rule's compliance result says why (`get_custom_compliance`). A path the device fails to return fails the backup.
"""

from collections.abc import Callable

from nautobot.dcim.models import Device
from yang_adapters import normalize, paths

from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.discovery import open_adapter
from nautobot_golden_config_extension_yang.models import YangSchema
from nautobot_golden_config_extension_yang.rules import YangSetupError, device_protocol, device_schema, platform_paths


def not_supported(device: Device, yang_schema: YangSchema, path: str) -> str:
    """Return the message for a rule path the device's software version does not have."""
    return (
        f"`{path}` is not in the YANG schema of {yang_schema}, so {device} cannot be checked for it. If the rule "
        "is new, run Discover YANG Schemas to bring its module into scope. If the path is still missing, this "
        "release does not support it: change the rule's path for this release, or scope the rule to other "
        "platforms."
    )


def check_paths(compiled, device: Device, yang_schema: YangSchema, rule_paths: list[str]) -> list[str]:
    """Return readable errors for paths the schema does not have, or that name no single node."""
    errors = []
    for path in rule_paths:
        try:
            normalize.require_in_schema(compiled, path)
        except paths.PathError:
            errors.append(not_supported(device, yang_schema, path))
    return errors


def collect_documents(device: Device, adapter_factory: Callable = open_adapter) -> tuple[dict[str, dict], list[str]]:
    """Read every YANG rule path of the device's platform; return the backup document and the paths left out.

    Raises:
        YangSetupError: When the platform has no YANG rules, the device has no schema, or no rule path is in it.
        Exception: Whatever the adapter raises when the device cannot be read; the backup fails with it.
    """
    all_paths = platform_paths(device.platform)
    if not all_paths:
        raise YangSetupError(f"{device.platform} has no JSON compliance rules, so there is nothing to back up.")
    yang_schema = device_schema(device)
    protocol = device_protocol(device, yang_schema)
    with using_schema(yang_schema) as compiled:
        unsupported = [path for path in all_paths if check_paths(compiled, device, yang_schema, [path])]
    rule_paths = [path for path in all_paths if path not in unsupported]
    if not rule_paths:
        raise YangSetupError(f"None of the rule paths of {device.platform} is in the YANG schema of {yang_schema}.")
    # The device read runs outside the schema lock, so devices that share a schema back up in parallel.
    with adapter_factory(device, protocol) as adapter:
        response = adapter.get_config(rule_paths)
    with using_schema(yang_schema) as compiled:
        tree = normalize.normalize_tree(compiled, normalize.response_tree(compiled, response, rule_paths))
        documents = {path: normalize.mask_secrets(normalize.extract(tree, path)) for path in rule_paths}
    return documents, unsupported
