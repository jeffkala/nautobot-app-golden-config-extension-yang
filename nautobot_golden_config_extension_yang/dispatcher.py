"""Nornir dispatchers for Golden Config's `custom_dispatcher` setting (ADR-0043, ADR-0045).

Mapping a network driver to one of these makes its platform a YANG platform: Golden Config's backup job reads
the platform's rule paths over the device's YANG protocol, the intended job turns the rendered YAML into JSON,
and the deploy job pushes approved config plans as YANG changes.

Golden Config passes a nautobot-plugin-nornir `NornirLogger`, whose methods take a finished message and no
format arguments, so messages here are built before logging.
"""

import json

import yaml
from nornir.core.task import Result, Task
from nornir_nautobot.exceptions import NornirNautobotException
from nornir_nautobot.plugins.tasks.dispatcher.default import DispatcherMixin, NetmikoDefault

from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.remediation import parse_plan, push


def _dump(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def intended_document(text: str) -> dict:
    """Parse the rendered intended template (YAML or JSON, keyed by rule path) into the intended document.

    Raises:
        ValueError: When the text is not a mapping of paths to documents.
    """
    try:
        document = yaml.safe_load(text) or {}
    except yaml.YAMLError as error:
        raise ValueError(f"The rendered template is not YAML or JSON: {error}") from error
    if not isinstance(document, dict):
        raise ValueError("The rendered template must be a mapping of rule paths to documents.")
    for path, value in document.items():
        if value is not None and not isinstance(value, dict):
            raise ValueError(f"The value for `{path}` must be a mapping (the document for that path), or empty.")
    return {str(path): value or {} for path, value in document.items()}


class YangDispatcher(DispatcherMixin):
    """Golden Config dispatcher methods for YANG platforms; combine with a nornir-nautobot dispatcher class."""

    yang_dispatcher = True  # How `rules.is_yang_driver` recognizes a YANG platform.

    @classmethod
    def get_config(  # pylint: disable=too-many-arguments,too-many-positional-arguments,unused-argument
        cls, task: Task, logger, obj, backup_file: str, remove_lines: list, substitute_lines: list, *args, **kwargs
    ) -> Result:
        """Back up the device's YANG rule paths as one JSON document. If the device fails to return a path, the backup fails.

        Paths the device's software version does not have are left out with a warning. Remove and replace lines do
        not apply: secrets are masked by leaf name instead.
        """
        try:
            documents, unsupported = collect_documents(obj)
            text = _dump(documents)
        # Device transports raise their own exception types; Golden Config expects this one, with the reason.
        except Exception as error:  # pylint: disable=broad-exception-caught
            message = f"YANG backup failed: {error or type(error).__name__}"
            logger.error(message, extra={"object": obj})
            raise NornirNautobotException(message) from error
        for path in unsupported:
            logger.warning(
                f"{obj.software_version} does not have `{path}`; its rule reports the device as not compliant.",
                extra={"object": obj},
            )
        cls._save_file(logger, backup_file, text)
        return Result(host=task.host, result={"config": text})

    @classmethod
    def generate_config(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        cls,
        task: Task,
        logger,
        obj,
        jinja_template: str,
        jinja_root_path: str,
        output_file_location: str,
        jinja_filters: dict | None = None,
        jinja_env=None,
    ) -> Result:
        """Render the intended template as Golden Config does, then store it as JSON keyed by rule path."""
        rendered = super().generate_config(
            task, logger, obj, jinja_template, jinja_root_path, output_file_location, jinja_filters, jinja_env
        )
        try:
            text = _dump(intended_document(rendered.result["config"]))
        except ValueError as error:
            message = f"Intended configuration for {obj} is not usable: {error}"
            logger.error(message, extra={"object": obj})
            raise NornirNautobotException(message) from error
        with open(output_file_location, "w", encoding="utf8") as handle:
            handle.write(text)
        return Result(host=task.host, result={"config": text})

    @classmethod
    def merge_config(  # pylint: disable=too-many-arguments,too-many-positional-arguments,unused-argument
        cls, task: Task, logger, obj, config: str, can_diff: bool = True
    ) -> Result:
        """Apply an approved config plan: validate its changes against the device's schema, then push them."""
        logger.info("YANG config merge starting", extra={"object": obj})
        try:
            changes = parse_plan(config)
            if not changes:
                logger.info("The config plan has no changes to apply.", extra={"object": obj})
                return Result(host=task.host, result={"changed": False, "result": "No changes."})
            results = push(obj, changes)
        # Device transports raise their own exception types; Golden Config expects this one, with the reason.
        except Exception as error:  # pylint: disable=broad-exception-caught
            message = f"YANG config merge failed: {error or type(error).__name__}"
            logger.error(message, extra={"object": obj})
            raise NornirNautobotException(message) from error
        detail = "\n".join(result.detail for result in results if result.detail)
        logger.info(f"YANG config merge ended: {len(changes)} change(s) applied. {detail}", extra={"object": obj})
        return Result(host=task.host, result={"changed": True, "result": detail}, changed=True)


class NokiaSrlYang(YangDispatcher, NetmikoDefault):
    """Nokia SR Linux over gNMI, NETCONF or RESTCONF; connectivity checks and the rest come from Netmiko."""
