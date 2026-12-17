"""A custom validator on Golden Config's `ComplianceRule` that checks YANG rule paths (ADR-0046)."""

import difflib

from nautobot.apps.models import CustomValidator
from yang_adapters import paths

from nautobot_golden_config_extension_yang.models import YangSchema
from nautobot_golden_config_extension_yang.rules import is_yang_rule, rule_paths
from nautobot_golden_config_extension_yang.schema_index import schema_index

CLOSEST_PATHS = 3


def path_errors(path: str, indexes: dict[str, dict]) -> list[str]:
    """Readable errors for one rule path checked against the path indexes of the platform's schemas."""
    try:
        segments = paths.parse(path)
    except paths.PathError as error:
        return [str(error)]
    keyless = paths.keyless(path)
    missing = [str(name) for name, index in indexes.items() if keyless not in index]
    if len(missing) == len(indexes):
        known = sorted({known_path for index in indexes.values() for known_path in index})
        closest = difflib.get_close_matches(keyless, known, n=CLOSEST_PATHS, cutoff=0.5)
        hint = f" Closest paths: {', '.join(f'`{match}`' for match in closest)}." if closest else ""
        return [f"`{keyless}` is not in the YANG schema of {', '.join(missing)}.{hint}"]
    errors = []
    # A list before the last node needs keys, or the path names no single node to compare.
    index = next(index for index in indexes.values() if keyless in index)
    nodes, module = [], None
    for segment in segments[:-1]:
        nodes.append(segment.name if segment.module == module else f"{segment.module}:{segment.name}")
        module = segment.module
        info = index.get("/".join(nodes))
        if info is not None and info.kind == "list" and not segment.keys:
            errors.append(f"List `{segment.name}` in `{path}` needs keys, for example `{segment.name}[name=...]`.")
    return errors


class ComplianceRuleYangPath(CustomValidator):
    """JSON rules on YANG platforms use custom compliance, and their paths are in the platform's schemas."""

    model = "nautobot_golden_config.compliancerule"

    def clean(self):
        """Check the rule's paths against every discovered schema of its platform; no schema means no check."""
        rule = self.context["object"]
        if rule.platform_id is None or not is_yang_rule(rule):
            return
        if not rule.custom_compliance:
            self.validation_error(
                {"custom_compliance": "YANG rules need custom compliance, which normalizes the data."}
            )
        if not rule_paths(rule):
            self.validation_error({"match_config": "Enter the canonical path the rule checks, one per line."})
        schemas = YangSchema.objects.filter(software_version__platform=rule.platform_id).select_related(
            "software_version", "device_type"
        )
        indexes = {str(yang_schema): schema_index(yang_schema) for yang_schema in schemas}
        if not indexes:
            return
        errors = [error for path in rule_paths(rule) for error in path_errors(path, indexes)]
        if errors:
            self.validation_error({"match_config": errors})


custom_validators = [ComplianceRuleYangPath]
