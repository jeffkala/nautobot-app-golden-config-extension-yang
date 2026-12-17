"""Choice sets for nautobot_golden_config_extension_yang."""

from nautobot.apps.choices import ChoiceSet


class ProtocolChoices(ChoiceSet):
    """Management protocols an adapter speaks."""

    GNMI = "gnmi"
    NETCONF = "netconf"
    RESTCONF = "restconf"

    CHOICES = (
        (GNMI, "gNMI"),
        (NETCONF, "NETCONF"),
        (RESTCONF, "RESTCONF"),
    )

    CSS_CLASSES = {
        GNMI: "info",
        NETCONF: "info",
        RESTCONF: "info",
    }


class CompileStatusChoices(ChoiceSet):
    """Result of compiling a YANG schema's in-scope modules with libyang."""

    PENDING = "pending"
    OK = "ok"
    MISSING_IMPORTS = "missing_imports"
    ERROR = "error"

    CHOICES = (
        (PENDING, "Pending"),
        (OK, "OK"),
        (MISSING_IMPORTS, "Missing imports"),
        (ERROR, "Error"),
    )

    CSS_CLASSES = {
        PENDING: "secondary",
        OK: "success",
        MISSING_IMPORTS: "warning",
        ERROR: "danger",
    }


class PathStatusChoices(ChoiceSet):
    """What discovery found when it read a rule path from the representative device."""

    VERIFIED = "verified"
    EMPTY = "empty"
    ERROR = "error"
    NOT_IN_SCHEMA = "not_in_schema"

    CHOICES = (
        (VERIFIED, "Verified"),
        (EMPTY, "Empty"),
        (ERROR, "Error"),
        (NOT_IN_SCHEMA, "Not in schema"),
    )
