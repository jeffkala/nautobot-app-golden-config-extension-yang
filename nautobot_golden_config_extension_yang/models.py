"""Models for Golden Config – YANG Extension."""

from urllib.parse import unquote

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.models import OrganizationalModel, PrimaryModel, extras_features
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from yang_adapters import normalize
from yang_adapters.paths import PathError

from nautobot_golden_config_extension_yang.choices import (
    AdoptionStatusChoices,
    CompileStatusChoices,
    DriftAcceptanceStatusChoices,
    ModuleOriginChoices,
    NodeKindChoices,
    ProtocolChoices,
    TrackedPathStatusChoices,
)

# Canonical paths are indexed with their SchemaSet; 512 characters keeps the unique index within MySQL limits.
PATH_MAX_LENGTH = 512


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class YangModule(PrimaryModel):  # pylint: disable=too-many-ancestors
    """One YANG module revision. Without a source it is an inventory row (outside the catalog scope)."""

    name = models.CharField(max_length=CHARFIELD_MAX_LENGTH)
    revision = models.CharField(max_length=10, blank=True, help_text="Latest revision date, YYYY-MM-DD.")
    namespace = models.CharField(max_length=CHARFIELD_MAX_LENGTH, blank=True)
    organization = models.CharField(max_length=CHARFIELD_MAX_LENGTH, blank=True)
    sha256 = models.CharField(
        max_length=64, blank=True, verbose_name="SHA-256", help_text="Hash of the source; empty without a source."
    )
    source = models.TextField(blank=True, help_text="YANG source text.")
    origin = models.CharField(max_length=20, choices=ModuleOriginChoices, default=ModuleOriginChoices.DEVICE)

    natural_key_field_names = ["name", "revision", "sha256"]

    class Meta:
        """Meta class."""

        ordering = ["name", "-revision"]
        unique_together = [["name", "revision", "sha256"]]
        verbose_name = "YANG module"

    def __str__(self):
        """Return `name@revision`."""
        return f"{self.name}@{self.revision}" if self.revision else self.name

    @property
    def conflicting_revisions(self):
        """Other modules with the same name and revision but different source (MH-7)."""
        if not self.sha256:
            return YangModule.objects.none()
        return (
            YangModule.objects.filter(name=self.name, revision=self.revision)
            .exclude(sha256__in=["", self.sha256])
            .exclude(pk=self.pk)
        )


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class SchemaSet(PrimaryModel):  # pylint: disable=too-many-ancestors
    """The module set one device advertises over one protocol, identified by its fingerprint."""

    fingerprint = models.CharField(
        max_length=64, unique=True, help_text="Hash of the advertised modules and the in-scope module sources."
    )
    inventory_fingerprint = models.CharField(
        max_length=64,
        db_index=True,
        blank=True,
        default="",
        help_text="Hash of the advertised modules, features and deviations only.",
    )
    protocol = models.CharField(max_length=20, choices=ProtocolChoices)
    discovered_at = models.DateTimeField(default=timezone.now)
    # A SchemaSet outlives the device it was first read from; other devices on the same version still bind to it.
    discovered_from = models.ForeignKey(
        to="dcim.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="yang_schema_sets"
    )
    compile_status = models.CharField(max_length=20, choices=CompileStatusChoices, default=CompileStatusChoices.PENDING)
    compile_log = models.TextField(blank=True)
    missing_imports = models.JSONField(default=list, blank=True)

    natural_key_field_names = ["fingerprint"]

    class Meta:
        """Meta class."""

        ordering = ["-discovered_at"]
        verbose_name = "schema set"

    def __str__(self):
        """Return protocol and short fingerprint."""
        return f"{self.get_protocol_display()} {self.fingerprint[:12]}"


class SchemaMember(OrganizationalModel):  # pylint: disable=too-many-ancestors
    """A module in a SchemaSet, with the features and deviations the device applies to it."""

    # Members, adoptions and tracked paths describe one SchemaSet and go with it.
    schema_set = models.ForeignKey(to=SchemaSet, on_delete=models.CASCADE, related_name="members")
    module = models.ForeignKey(to=YangModule, on_delete=models.PROTECT, related_name="memberships")
    features = models.JSONField(default=list, blank=True)
    deviations = models.JSONField(default=list, blank=True, help_text="Names of modules that deviate this one.")
    is_import_only = models.BooleanField(default=False)
    in_scope = models.BooleanField(default=False, help_text="Needed by a catalog path; source stored and compiled.")

    is_dynamic_group_associable_model = False

    natural_key_field_names = ["schema_set", "module"]

    class Meta:
        """Meta class."""

        ordering = ["schema_set", "module"]
        unique_together = [["schema_set", "module"]]

    def __str__(self):
        """Return module and SchemaSet."""
        return f"{self.module} in {self.schema_set}"


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class SchemaBinding(PrimaryModel):  # pylint: disable=too-many-ancestors
    """Which SchemaSet a SoftwareVersion (optionally per DeviceType) runs over a protocol."""

    # A binding only describes its SoftwareVersion and DeviceType; it goes with them.
    software_version = models.ForeignKey(
        to="dcim.SoftwareVersion", on_delete=models.CASCADE, related_name="yang_schema_bindings"
    )
    protocol = models.CharField(max_length=20, choices=ProtocolChoices)
    device_type = models.ForeignKey(
        to="dcim.DeviceType",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="yang_schema_bindings",
        help_text="Only for hardware-specific deviations; empty applies to every device type.",
    )
    schema_set = models.ForeignKey(to=SchemaSet, on_delete=models.PROTECT, related_name="bindings")

    natural_key_field_names = ["software_version", "protocol", "device_type"]

    class Meta:
        """Meta class."""

        ordering = ["software_version", "protocol"]
        unique_together = [["software_version", "protocol", "device_type"]]

    def __str__(self):
        """Return SoftwareVersion and protocol."""
        return f"{self.software_version} ({self.get_protocol_display()})"

    def clean(self):
        """Enforce one binding per SoftwareVersion and protocol without a DeviceType (NULLs are not unique)."""
        super().clean()
        if self.device_type_id is None:
            duplicates = SchemaBinding.objects.filter(
                software_version=self.software_version_id, protocol=self.protocol, device_type__isnull=True
            ).exclude(pk=self.pk)
            if duplicates.exists():
                raise ValidationError("A binding for this software version and protocol already exists.")


class ModuleAdoption(OrganizationalModel):  # pylint: disable=too-many-ancestors
    """Whether a module of a SchemaSet is used for rules (adopted) or ignored."""

    schema_set = models.ForeignKey(to=SchemaSet, on_delete=models.CASCADE, related_name="adoptions")
    module = models.ForeignKey(to=YangModule, on_delete=models.PROTECT, related_name="adoptions")
    status = models.CharField(max_length=20, choices=AdoptionStatusChoices, default=AdoptionStatusChoices.DISCOVERED)
    # Keep the adoption when the user who made it is removed.
    adopted_by = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="yang_module_adoptions",
    )
    adopted_at = models.DateTimeField(null=True, blank=True, editable=False)
    note = models.CharField(max_length=CHARFIELD_MAX_LENGTH, blank=True)
    review_detail = models.JSONField(
        default=dict,
        blank=True,
        editable=False,
        help_text="Path changes since the previous revision, when review is needed.",
    )

    is_dynamic_group_associable_model = False

    natural_key_field_names = ["schema_set", "module"]

    class Meta:
        """Meta class."""

        ordering = ["schema_set", "module"]
        unique_together = [["schema_set", "module"]]

    def __str__(self):
        """Return module and status."""
        return f"{self.module}: {self.get_status_display()}"

    def clean(self):
        """The module is a member of the schema set."""
        super().clean()
        if (
            self.schema_set_id
            and self.module_id
            and not SchemaMember.objects.filter(schema_set_id=self.schema_set_id, module_id=self.module_id).exists()
        ):
            raise ValidationError({"module": f"{self.module} is not a module of {self.schema_set}."})

    def save(self, *args, **kwargs):
        """Stamp `adopted_at` while the status is adopted, and clear it otherwise."""
        if self.status != AdoptionStatusChoices.ADOPTED:
            self.adopted_at = None
        elif self.adopted_at is None:
            self.adopted_at = timezone.now()
        super().save(*args, **kwargs)


class TrackedPath(OrganizationalModel):  # pylint: disable=too-many-ancestors
    """A catalog path in a SchemaSet and its verification probe result."""

    schema_set = models.ForeignKey(to=SchemaSet, on_delete=models.CASCADE, related_name="tracked_paths")
    canonical_path = models.CharField(max_length=PATH_MAX_LENGTH)
    node_kind = models.CharField(max_length=20, choices=NodeKindChoices)
    config = models.BooleanField(default=True)
    leaf_type = models.CharField(max_length=CHARFIELD_MAX_LENGTH, blank=True)
    status = models.CharField(
        max_length=20, choices=TrackedPathStatusChoices, default=TrackedPathStatusChoices.ADVERTISED
    )
    last_checked = models.DateTimeField(null=True, blank=True)
    detail = models.TextField(blank=True)

    is_dynamic_group_associable_model = False

    natural_key_field_names = ["schema_set", "canonical_path"]

    class Meta:
        """Meta class."""

        ordering = ["schema_set", "canonical_path"]
        unique_together = [["schema_set", "canonical_path"]]

    def __str__(self):
        """Return the path."""
        return self.canonical_path


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class YangRuleExtension(PrimaryModel):  # pylint: disable=too-many-ancestors
    """YANG settings for a Golden Config `yang` compliance rule (ADR-0004, ADR-0030)."""

    # The extension has no meaning without its Golden Config rule.
    compliance_rule = models.OneToOneField(
        to="nautobot_golden_config.ComplianceRule", on_delete=models.CASCADE, related_name="yang_extension"
    )
    canonical_path = models.CharField(
        max_length=PATH_MAX_LENGTH,
        blank=True,
        help_text="The rule's path in canonical form. Empty derives it from the rule's Config to Match.",
    )
    protocol = models.CharField(
        max_length=20, choices=ProtocolChoices, blank=True, help_text="Empty uses the platform default."
    )
    gnmi_origin = models.CharField(
        max_length=CHARFIELD_MAX_LENGTH, blank=True, verbose_name="gNMI origin", help_text="Empty derives it."
    )
    ignore_paths = models.JSONField(
        default=list, blank=True, help_text="Paths below the rule's node to leave out of the comparison."
    )
    normalize_options = models.JSONField(
        default=dict,
        blank=True,
        help_text="`strip_defaults` and `mask_secrets` (true or false), and `secret_leaves` (a list of leaf names).",
    )

    natural_key_field_names = ["compliance_rule"]

    class Meta:
        """Meta class."""

        ordering = ["compliance_rule"]
        verbose_name = "YANG rule extension"

    def __str__(self):
        """Return the rule and path."""
        return f"{self.compliance_rule}: {self.canonical_path}"

    def clean(self):
        """The rule is a `yang` rule, the canonical path is its path, and the options are known ones."""
        super().clean()
        errors = {}
        if self.compliance_rule_id:
            if self.compliance_rule.config_type != ComplianceRuleConfigTypeChoice.TYPE_YANG:
                errors["compliance_rule"] = "YANG settings extend compliance rules with config type YANG."
            elif not self.compliance_rule.custom_compliance:
                # Golden Config calls this app's normalized comparison only for rules with custom compliance on.
                errors["compliance_rule"] = (
                    "Turn on Custom Compliance on the Golden Config rule first, so its comparison is normalized."
                )
            elif self.canonical_path:
                try:
                    expected = restconf_tail(normalize.canonical_to_restconf(self.canonical_path))
                except PathError as error:
                    errors["canonical_path"] = str(error)
                else:
                    if expected != restconf_tail(self.compliance_rule.match_config):
                        errors["canonical_path"] = (
                            f"`{self.canonical_path}` is not the rule's path "
                            f"`{self.compliance_rule.match_config.strip()}`."
                        )
        errors.update(_normalize_option_errors(self.normalize_options))
        if not isinstance(self.ignore_paths, list) or not all(isinstance(p, str) for p in self.ignore_paths):
            errors["ignore_paths"] = "Give a list of paths."
        if errors:
            raise ValidationError(errors)


def restconf_tail(path: str) -> str:
    """A RESTCONF path from its first `module:node` segment, percent-decoded, so roots and encodings compare equal."""
    segments = path.strip().strip("/").split("/")
    start = next((i for i, segment in enumerate(segments) if ":" in segment.split("=", 1)[0]), len(segments))
    return unquote("/".join(segments[start:]))


def _normalize_option_errors(options) -> dict:
    """Validate `YangRuleExtension.normalize_options` against the keys and types backups and compliance use."""
    if not isinstance(options, dict):
        return {"normalize_options": "Give an object of options."}
    unknown = sorted(set(options) - {"strip_defaults", "mask_secrets", "secret_leaves"})
    if unknown:
        return {"normalize_options": f"Unknown options: {', '.join(unknown)}."}
    for key in ("strip_defaults", "mask_secrets"):
        if key in options and not isinstance(options[key], bool):
            return {"normalize_options": f"`{key}` must be true or false."}
    leaves = options.get("secret_leaves", [])
    if not isinstance(leaves, list) or not all(isinstance(leaf, str) for leaf in leaves):
        return {"normalize_options": "`secret_leaves` must be a list of leaf names."}
    return {}


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class YangPlatformSetting(PrimaryModel):  # pylint: disable=too-many-ancestors
    """The protocol used for a platform's YANG rules, set by discovery unless overridden (MH-8)."""

    # A platform setting has no meaning without its platform.
    platform = models.OneToOneField(to="dcim.Platform", on_delete=models.CASCADE, related_name="yang_setting")
    default_protocol = models.CharField(max_length=20, choices=ProtocolChoices)
    overridden = models.BooleanField(
        default=False, help_text="Set by a user; discovery no longer changes the default protocol."
    )

    natural_key_field_names = ["platform"]

    class Meta:
        """Meta class."""

        ordering = ["platform"]
        verbose_name = "YANG platform setting"

    def __str__(self):
        """Return platform and protocol."""
        return f"{self.platform}: {self.get_default_protocol_display()}"


# Related objects that a DriftAcceptance's string, table row and API representation read.
DRIFT_ACCEPTANCE_RELATED = (
    "config_compliance__device",
    "config_compliance__rule__feature",
    "config_compliance__rule__platform",
    "accepted_by",
)


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class DriftAcceptance(PrimaryModel):  # pylint: disable=too-many-ancestors
    """A non-compliant Golden Config result accepted as a documented exception (SH-1).

    It covers the drift as it was when accepted: if the missing or extra configuration changes, or the
    acceptance expires, the result counts as unaccepted drift again.
    """

    # Golden Config keeps one ConfigCompliance per device and rule and updates it on every run.
    config_compliance = models.ForeignKey(
        to="nautobot_golden_config.ConfigCompliance", on_delete=models.CASCADE, related_name="drift_acceptances"
    )
    # Set from the request that creates the acceptance; kept when the user is removed.
    accepted_by = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        editable=False,
        related_name="yang_drift_acceptances",
    )
    reason = models.TextField(help_text="Why the drift is accepted, for example a change ticket or risk decision.")
    expires = models.DateField(help_text="The day after which the drift counts as unaccepted again.")
    accepted_missing = models.JSONField(default=list, blank=True, editable=False)
    accepted_extra = models.JSONField(default=list, blank=True, editable=False)

    is_dynamic_group_associable_model = False

    class Meta:
        """Meta class."""

        ordering = ["-expires"]

    def __str__(self):
        """Return the compliance result and the expiry."""
        return f"{self.config_compliance} (until {self.expires})"

    def clean(self):
        """Only non-compliant results can be accepted, and only until a future day."""
        super().clean()
        errors = {}
        if self.config_compliance_id and self.config_compliance.compliance and self._state.adding:
            errors["config_compliance"] = "This result is compliant; there is no drift to accept."
        if self.expires and self._state.adding and self.expires <= timezone.localdate():
            errors["expires"] = "Choose a day after today."
        if not self._state.adding:
            stored = DriftAcceptance.objects.filter(pk=self.pk).values_list("config_compliance", flat=True).first()
            if stored is not None and stored != self.config_compliance_id:
                # The recorded missing and extra configuration belong to the original result.
                errors["config_compliance"] = "An acceptance cannot move to another compliance result."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        """Record the drift being accepted when the acceptance is created."""
        if self._state.adding:
            self.accepted_missing = self.config_compliance.missing
            self.accepted_extra = self.config_compliance.extra
        super().save(*args, **kwargs)

    @property
    def status(self) -> str:
        """`DriftAcceptanceStatusChoices` value: whether this still covers the current result."""
        compliance = self.config_compliance
        if compliance.compliance:
            return DriftAcceptanceStatusChoices.RESOLVED
        if self.expires < timezone.localdate():
            return DriftAcceptanceStatusChoices.EXPIRED
        if compliance.missing != self.accepted_missing or compliance.extra != self.accepted_extra:
            return DriftAcceptanceStatusChoices.CHANGED
        return DriftAcceptanceStatusChoices.ACTIVE

    def get_status_display(self) -> str:
        """Human label of `status`."""
        return DriftAcceptanceStatusChoices.as_dict()[self.status]
