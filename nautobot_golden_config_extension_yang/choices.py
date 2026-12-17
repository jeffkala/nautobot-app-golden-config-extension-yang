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


class ModuleOriginChoices(ChoiceSet):
    """Where a module's YANG source came from."""

    DEVICE = "device"
    PUBLIC_CATALOG = "public_catalog"
    UPLOADED = "uploaded"

    CHOICES = (
        (DEVICE, "Device"),
        (PUBLIC_CATALOG, "Public catalog"),
        (UPLOADED, "Uploaded"),
    )


class CompileStatusChoices(ChoiceSet):
    """Result of compiling a SchemaSet's in-scope modules with libyang."""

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


class AdoptionStatusChoices(ChoiceSet):
    """Whether a module is used for rules on a SchemaSet."""

    DISCOVERED = "discovered"
    ADOPTED = "adopted"
    IGNORED = "ignored"
    NEEDS_REVIEW = "needs_review"

    CHOICES = (
        (DISCOVERED, "Discovered"),
        (ADOPTED, "Adopted"),
        (IGNORED, "Ignored"),
        (NEEDS_REVIEW, "Needs review"),
    )


class NodeKindChoices(ChoiceSet):
    """YANG data node kinds."""

    CONTAINER = "container"
    LIST = "list"
    LEAF = "leaf"
    LEAF_LIST = "leaf-list"

    CHOICES = (
        (CONTAINER, "Container"),
        (LIST, "List"),
        (LEAF, "Leaf"),
        (LEAF_LIST, "Leaf-list"),
    )


class TrackedPathStatusChoices(ChoiceSet):
    """Verification probe result for a path."""

    ADVERTISED = "advertised"
    VERIFIED = "verified"
    EMPTY = "empty"
    ERROR = "error"

    CHOICES = (
        (ADVERTISED, "Advertised"),
        (VERIFIED, "Verified"),
        (EMPTY, "Empty"),
        (ERROR, "Error"),
    )


class DriftAcceptanceStatusChoices(ChoiceSet):
    """Whether a drift acceptance still covers its compliance result (computed, not stored)."""

    ACTIVE = "active"
    EXPIRED = "expired"
    CHANGED = "changed"
    RESOLVED = "resolved"

    CHOICES = (
        (ACTIVE, "Active"),
        (EXPIRED, "Expired"),
        (CHANGED, "Drift changed"),
        (RESOLVED, "Resolved"),
    )
