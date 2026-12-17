"""Nornir dispatchers for Golden Config's `custom_dispatcher` setting (ADR-0030)."""

from nornir.core.task import Result, Task
from nornir_nautobot.plugins.tasks.dispatcher.default import NetmikoDefault

from nautobot_golden_config_extension_yang.backup import collect_yang_config


class YangDispatcherMixin:  # pylint: disable=too-few-public-methods
    """Adds `get_yang_config`, the backup method of Golden Config `yang` rules, over gNMI or NETCONF."""

    @classmethod
    def get_yang_config(cls, task: Task, logger, obj, paths: list[str]) -> Result:  # pylint: disable=unused-argument
        """Back up each rule path; Golden Config writes one file per path from the result."""
        return Result(host=task.host, result=collect_yang_config(obj, paths))


class NokiaSrlYang(YangDispatcherMixin, NetmikoDefault):
    """Nokia SR Linux: CLI backups through Netmiko as before, YANG rule backups through gNMI or NETCONF."""
