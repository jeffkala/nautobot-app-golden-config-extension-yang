"""Validate Golden Config intended YANG documents against a release's SchemaSet (SPEC 6.6, MH-7 pre-flight).

Golden Config's intended job writes one JSON document per `yang` rule path to the intended repository
(nautobot-app-golden-config#1185). Each is validated against the SchemaSet of the device's release, or of the
release it will be upgraded to, with readable messages.
"""

import json
import os
from dataclasses import dataclass, field

from nautobot.dcim.models import Device
from nautobot.extras.datasources.git import ensure_git_repository
from nautobot_golden_config.utilities.helper import render_jinja_template
from nautobot_golden_config.utilities.yang import (
    get_yang_file_path,
    get_yang_rules,
    strip_template_extension,
)
from yang_adapters import normalize, paths
from yang_adapters.schema import CompiledSchema

from nautobot_golden_config_extension_yang.rules import yang_rule


@dataclass
class DocumentCheck:
    """The result for one rule path of one device."""

    rule_path: str
    feature: str
    errors: list[str] = field(default_factory=list)
    missing: bool = False


def intended_documents(device: Device, settings, logger) -> dict[str, tuple[object, dict | None]]:
    """Map each `yang` rule path of the device's platform to `(rule, document)`.

    The document is `None` when Golden Config's intended job has not written it.
    """
    repository = settings.intended_repository
    ensure_git_repository(repository, logger=logger)
    folder = render_jinja_template(device, logger, strip_template_extension(settings.intended_path_template))
    documents = {}
    for rule, yang_path in get_yang_rules().get(str(device.platform.network_driver), []):
        file_path = get_yang_file_path(repository.filesystem_path, folder, yang_path, ".json")
        document = None
        if os.path.isfile(file_path):
            with open(file_path, encoding="utf8") as handle:
                document = json.load(handle)
        documents[yang_path.path] = (rule, document)
    return documents


def check_documents(
    compiled: CompiledSchema, documents: dict[str, tuple[object, dict | None]], protocol: str
) -> list[DocumentCheck]:
    """Validate each intended document at its rule's canonical path; missing documents are reported, not failed."""
    checks = []
    for rule_path, (rule, document) in sorted(documents.items()):
        check = DocumentCheck(rule_path=rule_path, feature=str(rule.feature))
        if document is None:
            check.missing = True
        else:
            try:
                canonical = yang_rule(rule, protocol).canonical_path or normalize.restconf_to_canonical(
                    compiled, rule_path
                )
                normalize.require_in_schema(compiled, canonical)
                check.errors = normalize.validate_document(compiled, document, canonical)
            except paths.PathError as error:
                check.errors = [str(error)]
        checks.append(check)
    return checks
