"""Models for Golden Config – YANG Extension (ADR-0044): one YANG schema per software version, and module sources."""

from functools import reduce
from operator import or_

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.models import PrimaryModel, extras_features

from nautobot_golden_config_extension_yang.choices import CompileStatusChoices, ProtocolChoices


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class YangModule(PrimaryModel):  # pylint: disable=too-many-ancestors
    """The source of one YANG module revision that a schema compiles, shared by every schema that uses it."""

    name = models.CharField(max_length=CHARFIELD_MAX_LENGTH)
    revision = models.CharField(max_length=10, blank=True, help_text="Latest revision date, YYYY-MM-DD.")
    sha256 = models.CharField(max_length=64, verbose_name="SHA-256", help_text="Hash of the source.")
    source = models.TextField(help_text="YANG source text.")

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
        """Return other modules with the same name and revision but a different source."""
        return YangModule.objects.filter(name=self.name, revision=self.revision).exclude(pk=self.pk)


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class YangSchema(PrimaryModel):  # pylint: disable=too-many-ancestors
    """What one software version (optionally one device type on it) supports in YANG, as discovery found it.

    `modules` is the inventory advertised over `protocol`: one `{"name", "revision", "features", "deviations",
    "import_only"}` entry per module, plus `"sha256"` on in-scope modules, whose source is a `YangModule`.
    `path_status` maps each rule path to `{"status", "kind", "type", "detail", "checked"}`.
    """

    # A schema only describes its software version and device type; it goes with them.
    software_version = models.ForeignKey(
        to="dcim.SoftwareVersion", on_delete=models.CASCADE, related_name="yang_schemas"
    )
    device_type = models.ForeignKey(
        to="dcim.DeviceType",
        on_delete=models.CASCADE,
        related_name="yang_schemas",
        blank=True,
        null=True,
        help_text="Only for hardware whose modules or deviations differ from the rest of the version.",
    )
    protocol = models.CharField(
        max_length=20, choices=ProtocolChoices, help_text="The protocol backups and remediation use."
    )
    protocols = models.JSONField(default=list, blank=True, help_text="Every protocol that answered at discovery.")
    modules = models.JSONField(default=list, blank=True, help_text="The module inventory advertised over `protocol`.")
    fingerprint = models.CharField(max_length=64, help_text="Hash of the module inventory and the in-scope sources.")
    compile_status = models.CharField(max_length=20, choices=CompileStatusChoices, default=CompileStatusChoices.PENDING)
    compile_log = models.TextField(blank=True)
    missing_imports = models.JSONField(default=list, blank=True)
    path_status = models.JSONField(default=dict, blank=True, help_text="What discovery read at each rule path.")
    discovered_at = models.DateTimeField(default=timezone.now)
    # The schema outlives the device it was read from; other devices on the same version still use it.
    discovered_from = models.ForeignKey(
        to="dcim.Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="yang_schemas"
    )

    natural_key_field_names = ["software_version", "device_type"]

    class Meta:
        """Meta class."""

        ordering = ["software_version", "device_type"]
        unique_together = [["software_version", "device_type"]]
        verbose_name = "YANG schema"

    def __str__(self):
        """Return the software version, and the device type when there is one."""
        return f"{self.software_version} ({self.device_type})" if self.device_type_id else str(self.software_version)

    def clean(self):
        """Reject a second schema without a device type for the same software version, because the database does not treat NULLs as duplicates."""
        super().clean()
        if self.device_type_id is None and self.software_version_id is not None:
            duplicate = YangSchema.objects.filter(software_version=self.software_version_id, device_type__isnull=True)
            if duplicate.exclude(pk=self.pk).exists():
                raise ValidationError({"software_version": "This software version already has a YANG schema."})

    def get_protocol_class(self):
        """Return the badge color of the protocol, for `ChoiceFieldColumn`."""
        return ProtocolChoices.CSS_CLASSES.get(self.protocol)

    def get_compile_status_class(self):
        """Return the badge color of the compile status, for `ChoiceFieldColumn`."""
        return CompileStatusChoices.CSS_CLASSES.get(self.compile_status)

    @property
    def module_keys(self) -> list[tuple[str, str, str]]:
        """`(name, revision, sha256)` of each in-scope module."""
        return [
            (entry["name"], entry.get("revision", ""), entry["sha256"]) for entry in self.modules if "sha256" in entry
        ]

    def in_scope_modules(self):
        """Return the stored `YangModule` sources this schema compiles."""
        keys = self.module_keys
        if not keys:
            return YangModule.objects.none()
        return YangModule.objects.filter(
            reduce(or_, (Q(name=name, revision=revision, sha256=sha256) for name, revision, sha256 in keys))
        )

    @property
    def features(self) -> set[str]:
        """Every feature the device reported, for compiling."""
        return {feature for entry in self.modules for feature in entry.get("features", ())}
