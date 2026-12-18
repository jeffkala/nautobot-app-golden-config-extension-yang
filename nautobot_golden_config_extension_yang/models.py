"""Models for Golden Config – YANG Extension (ADR-0044, ADR-0048): one YANG schema per software version, its module sources and its config paths."""

from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse
from django.utils import timezone
from nautobot.apps.constants import CHARFIELD_MAX_LENGTH
from nautobot.apps.models import BaseModel, PrimaryModel, TreeModel, extras_features
from yang_adapters.schema import PathInfo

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
    "import_only"}` entry per module, plus `"sha256"` on each module discovery stored a source for (a `YangModule`).
    Submodules and other sources the device does not advertise are added as `{"name", "revision", "sha256"}`.
    `path_status` maps each rule and catalog path to `{"status", "kind", "type", "detail", "checked"}`.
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
        max_length=20,
        choices=ProtocolChoices,
        verbose_name="Preferred protocol",
        help_text="The protocol backups, compliance and remediation use for this software version.",
    )
    protocols = models.JSONField(
        default=list,
        blank=True,
        verbose_name="Protocols that answered",
        help_text="Every protocol the device answered on at discovery; the preferred protocol is chosen from these.",
    )
    modules = models.JSONField(default=list, blank=True, help_text="The module inventory advertised over `protocol`.")
    fingerprint = models.CharField(max_length=64, help_text="Hash of the module inventory and the module sources.")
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

    @property
    def module_keys(self) -> list[tuple[str, str, str]]:
        """`(name, revision, sha256)` of each module with a stored source."""
        return [
            (entry["name"], entry.get("revision", ""), entry["sha256"]) for entry in self.modules if "sha256" in entry
        ]

    def source_modules(self):
        """Return the stored `YangModule` sources this schema compiles: every source discovery stored for it."""
        return YangModule.objects.filter(sha256__in=[sha256 for _, _, sha256 in self.module_keys])

    @property
    def module_count(self) -> int:
        """The number of modules in the schema's inventory, as its Modules tab lists them."""
        return len(self.modules)

    def path_index(self) -> dict[str, PathInfo]:
        """Return the schema's config paths from its `YangPath` rows, keyed by path; one query."""
        return {
            path: PathInfo(path, kind, True, type_ or None, module, description)
            for path, kind, type_, module, description in self.paths.values_list(
                "path", "kind", "type", "module", "description"
            )
        }

    @property
    def features(self) -> set[str]:
        """Every feature the device reported, for compiling."""
        return {feature for entry in self.modules for feature in entry.get("features", ())}


def module_source_url(yang_schema_pk, module: str) -> str:
    """Return the URL that opens the source of `module` that a schema compiled."""
    return reverse(
        "plugins:nautobot_golden_config_extension_yang:yangschema_module_source",
        kwargs={"pk": yang_schema_pk, "module": module},
    )


# Paths are stored without list keys. The longest SR Linux 26.7 config path is 262 characters; MySQL limits
# an index to 3072 bytes (768 four-byte characters), which the unique index below must fit in with the schema ID.
PATH_MAX_LENGTH = 512


@extras_features("graphql")
class YangPath(TreeModel, BaseModel):
    """One config node of a schema's release, as discovery indexed it (ADR-0048).

    Discovery replaces a schema's rows whenever its fingerprint changes, so nothing outside the schema's own tree may
    link to a row; anything a user records about a path lives on Golden Config's rules.
    """

    yang_schema = models.ForeignKey(to=YangSchema, on_delete=models.CASCADE, related_name="paths")
    parent = models.ForeignKey(
        to="self",
        on_delete=models.CASCADE,
        related_name="children",
        blank=True,
        null=True,
        help_text="The node this one is inside; empty for top-level nodes.",
    )
    path = models.CharField(max_length=PATH_MAX_LENGTH, db_index=True, help_text="Canonical path without list keys.")
    kind = models.CharField(max_length=20, help_text="YANG keyword: container, list, leaf or leaf-list.")
    type = models.CharField(max_length=CHARFIELD_MAX_LENGTH, blank=True, help_text="Leaf type.")
    module = models.CharField(max_length=CHARFIELD_MAX_LENGTH, help_text="The module that defines the node.")
    description = models.TextField(blank=True)

    natural_key_field_names = ["yang_schema", "path"]

    @property
    def module_source_url(self) -> str:
        """Return the URL that opens the source of the module defining this node, as the schema compiled it."""
        return module_source_url(self.yang_schema_id, self.module)

    class Meta:
        """Meta class."""

        # The schema's ID, not the schema: ordering by the relation would join its software version and device type.
        ordering = ["yang_schema_id", "path"]
        unique_together = [["yang_schema", "path"]]
        verbose_name = "YANG path"

    def __str__(self):
        """Return the path."""
        return self.path

    @property
    def display(self) -> str:
        """The path, which already names every ancestor; `TreeModel`'s default builds that from a `name` field."""
        return self.path

    @property
    def node_name(self) -> str:
        """The node's own segment of the path, prefixed with its module where the module changes from the parent."""
        return self.path.rsplit("/", 1)[-1]
