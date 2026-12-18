"""A custom validator on Golden Config's `ComplianceRule` that checks YANG rule paths (ADR-0046, ADR-0048)."""

import difflib
from collections.abc import Callable

from nautobot.apps.models import CustomValidator
from yang_adapters import paths

from nautobot_golden_config_extension_yang.models import YangPath, YangSchema
from nautobot_golden_config_extension_yang.rules import is_yang_rule, rule_paths

CLOSEST_PATHS = 3


def _prefixes(path: str) -> list[str]:
    """Return the keyless schema paths of `path` and of each node above it."""
    nodes, module, prefixes = [], None, []
    for segment in paths.parse(path):
        nodes.append(segment.name if segment.module == module else f"{segment.module}:{segment.name}")
        module = segment.module
        prefixes.append("/".join(nodes))
    return prefixes


def path_errors(path: str, kinds: dict[str, dict[str, str]], known_paths: Callable[[], list[str]]) -> list[str]:
    """Return readable errors for one rule path.

    `kinds` maps each schema's name to the node kind of the config paths it has (at least `path` and the nodes above
    it). `known_paths` returns every config path of the schemas, for suggesting the closest ones.
    """
    try:
        segments = paths.parse(path)
    except paths.PathError as error:
        return [str(error)]
    keyless = paths.keyless(path)
    missing = [name for name, schema_kinds in kinds.items() if keyless not in schema_kinds]
    if len(missing) == len(kinds):
        closest = difflib.get_close_matches(keyless, known_paths(), n=CLOSEST_PATHS, cutoff=0.5)
        hint = f" Closest paths: {', '.join(f'`{match}`' for match in closest)}." if closest else ""
        return [f"`{keyless}` is not a config path in the YANG schema of {', '.join(missing)}.{hint}"]
    errors = []
    # A list before the last node needs keys, or the path names no single node to compare.
    schema_kinds = next(schema_kinds for schema_kinds in kinds.values() if keyless in schema_kinds)
    for segment, prefix in zip(segments[:-1], _prefixes(path)[:-1]):
        if schema_kinds.get(prefix) == "list" and not segment.keys:
            errors.append(f"List `{segment.name}` in `{path}` needs keys, for example `{segment.name}[name=...]`.")
    return errors


class ComplianceRuleYangPath(CustomValidator):
    """Require JSON rules on YANG platforms to use custom compliance and to name paths that exist in the platform's schemas."""

    model = "nautobot_golden_config.compliancerule"

    def clean(self):
        """Check the rule's paths against the config paths of every discovered schema of its platform.

        Without a schema, only the path syntax is checked.
        """
        rule = self.context["object"]
        if rule.platform_id is None or not is_yang_rule(rule):
            return
        errors: dict[str, list[str]] = {}
        if not rule.custom_compliance:
            errors["custom_compliance"] = ["YANG rules need custom compliance, which normalizes the data."]
        rule_path_list = rule_paths(rule)
        if not rule_path_list:
            errors["match_config"] = ["Enter the canonical path the rule checks, one per line."]
        path_errors_found = []
        parsed = []
        for path in rule_path_list:
            try:
                paths.parse(path)
            except paths.PathError as error:
                path_errors_found.append(str(error))
                continue
            parsed.append(path)
        schemas = list(
            YangSchema.objects.filter(software_version__platform=rule.platform_id).select_related(
                "software_version", "device_type"
            )
        )
        if schemas:
            wanted = {prefix for path in parsed for prefix in _prefixes(path)}
            kinds: dict[str, dict[str, str]] = {str(yang_schema): {} for yang_schema in schemas}
            names = {yang_schema.pk: str(yang_schema) for yang_schema in schemas}
            for schema_pk, path, kind in YangPath.objects.filter(yang_schema__in=schemas, path__in=wanted).values_list(
                "yang_schema_id", "path", "kind"
            ):
                kinds[names[schema_pk]][path] = kind

            def known_paths() -> list[str]:
                return sorted(
                    set(YangPath.objects.filter(yang_schema__in=schemas).values_list("path", flat=True).distinct())
                )

            path_errors_found.extend(error for path in parsed for error in path_errors(path, kinds, known_paths))
        if path_errors_found:
            errors.setdefault("match_config", []).extend(path_errors_found)
        if errors:
            self.validation_error(errors)


custom_validators = [ComplianceRuleYangPath]
