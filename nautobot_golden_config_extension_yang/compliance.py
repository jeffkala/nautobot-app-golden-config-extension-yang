"""Compliance for YANG rules: Golden Config's `get_custom_compliance` (ADR-0043).

Golden Config imports `get_custom_compliance` while its models module loads, so this module imports Golden
Config's models only inside functions.
"""

from types import SimpleNamespace

from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from yang_adapters import normalize, paths
from yang_adapters.schema import CompiledSchema

from nautobot_golden_config_extension_yang.backup import check_paths
from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.rules import YangSetupError, device_schema, is_yang_rule, rule_paths


def _result(compliance: bool, ordered: bool, missing: tuple | list = (), extra: tuple | list = ()) -> dict:
    return {
        "compliance": compliance,
        "compliance_int": int(compliance),
        "ordered": ordered,
        "missing": list(missing),
        "extra": list(extra),
    }


def normalized_intended(compiled: CompiledSchema, path: str, document: dict | None) -> tuple[dict, list[str]]:
    """Validate and normalize the intended document for `path`.

    Return the document and no errors, or `{}` and readable errors when validation fails.
    """
    errors = normalize.validate_document(compiled, document or {}, path)
    if errors:
        return {}, [f"`{path}`: {error}" for error in errors]
    return normalize.normalize_document(compiled, document or {}, path), []


def _intended_documents(device, rule_path_list: list[str], documents: dict) -> tuple[dict, list[str]]:
    """Validate and normalize the intended document of each rule path, secrets masked; return it and the errors.

    Raises:
        YangSetupError: When the device has no YANG schema.
        paths.PathError: When a rule path is not a valid canonical path.
    """
    yang_schema = device_schema(device)
    intended = {}
    with using_schema(yang_schema) as compiled:
        errors = check_paths(compiled, device, yang_schema, rule_path_list)
        if errors:
            return intended, errors
        for path in rule_path_list:
            document, path_errors = normalized_intended(compiled, path, documents.get(path))
            errors.extend(path_errors)
            intended[path] = normalize.mask_secrets(document)
    return intended, errors


def get_custom_compliance(obj) -> dict:
    """Return the compliance of one `ConfigCompliance`; rules that are not YANG rules use Golden Config's own functions.

    Validate each rule path's intended document against the device's YANG schema, normalize it the way backups are
    normalized, mask secrets, and compare it with Golden Config's JSON comparison. Invalid intended data, or a
    device without a schema, is non-compliant with the reason in `missing`.
    """
    # Deferred to call time: this function is imported while Golden Config's models module loads.
    from nautobot_golden_config.models import FUNC_MAPPER  # pylint: disable=import-outside-toplevel

    rule = obj.rule
    if not is_yang_rule(rule):
        return FUNC_MAPPER[rule.config_type](obj=obj)
    rule_path_list = rule_paths(rule)
    try:
        intended, errors = _intended_documents(obj.device, rule_path_list, obj.intended or {})
    except (YangSetupError, paths.PathError) as error:
        return _result(False, rule.config_ordered, missing=[str(error)])
    if errors:
        return _result(False, rule.config_ordered, missing=["Intended data is not valid:", *errors])
    actual_documents = obj.actual or {}
    # Normalization already sorted every list whose order does not matter, so order is compared as-is.
    normalized = SimpleNamespace(
        actual={path: actual_documents.get(path) or {} for path in rule_path_list}, intended=intended, ordered=False
    )
    details = FUNC_MAPPER[ComplianceRuleConfigTypeChoice.TYPE_JSON](obj=normalized)
    details["ordered"] = rule.config_ordered
    return details
