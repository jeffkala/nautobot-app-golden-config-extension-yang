"""Compliance for Golden Config `yang` rules with libyang normalization (Golden Config's `get_custom_compliance`).

Golden Config imports `get_custom_compliance` while its models module loads, so this module imports Golden
Config's models only inside functions.
"""

from types import SimpleNamespace

from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from yang_adapters import normalize

from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.rules import (
    YangRule,
    YangSetupError,
    bound_schema_set,
    default_protocol,
    yang_rule,
)


def _result(compliance: bool, ordered: bool, missing="", extra="") -> dict:
    return {
        "compliance": compliance,
        "compliance_int": int(compliance),
        "ordered": ordered,
        "missing": missing,
        "extra": extra,
    }


def normalized_intended(compiled, settings: YangRule, intended: dict | None) -> tuple[str, dict, list[str]]:
    """The rule's canonical path, its normalized intended document, and validation errors (then `{}`)."""
    canonical = settings.canonical_path or normalize.restconf_to_canonical(compiled, settings.path)
    errors = normalize.validate_document(compiled, intended or {}, canonical)
    if errors:
        return canonical, {}, errors
    document = normalize.normalize_document(compiled, intended or {}, canonical, strip_defaults=settings.strip_defaults)
    return canonical, document, []


def get_custom_compliance(obj) -> dict:
    """Compliance of one `ConfigCompliance`; rules that are not `yang` use Golden Config's own functions.

    The intended document is validated and normalized against the device's SchemaSet the way backups are, the
    rule's masking and ignored paths apply to both sides, and Golden Config's `yang` comparison reports the
    differences. Invalid intended data, or a device without a schema, is non-compliant with the reason in
    `missing`.
    """
    # Deferred to call time: this function is imported while Golden Config's models module loads.
    from nautobot_golden_config.models import FUNC_MAPPER  # pylint: disable=import-outside-toplevel

    rule = obj.rule
    if rule.config_type != ComplianceRuleConfigTypeChoice.TYPE_YANG:
        return FUNC_MAPPER[rule.config_type](obj=obj)
    try:
        settings = yang_rule(rule, default_protocol(obj.device.platform))
        with using_schema(bound_schema_set(obj.device, settings.protocol)) as compiled:
            _canonical, intended, errors = normalized_intended(compiled, settings, obj.intended)
            if errors:
                return _result(False, rule.config_ordered, missing=["Intended data is not valid:", *errors])
    except (YangSetupError, ValueError) as error:
        return _result(False, rule.config_ordered, missing=[str(error)])
    # Normalization already sorted every list whose order does not matter, so order is compared as-is.
    normalized = SimpleNamespace(
        actual=settings.apply(obj.actual or {}),
        intended=settings.apply(intended),
        rule=SimpleNamespace(config_ordered=True),
    )
    details = FUNC_MAPPER[ComplianceRuleConfigTypeChoice.TYPE_YANG](obj=normalized)
    details["ordered"] = rule.config_ordered
    return details
