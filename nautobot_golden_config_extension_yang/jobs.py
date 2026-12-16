"""Jobs for nautobot_golden_config_extension_yang."""

from django.db.models import Q
from nautobot.apps.jobs import BooleanVar, Job, MultiObjectVar, ObjectVar, register_jobs
from nautobot.dcim.models import Device, SoftwareVersion
from nautobot_golden_config.models import GoldenConfig

from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, compile_schema_set, representative_devices
from nautobot_golden_config_extension_yang.models import SchemaBinding, YangPlatformSetting
from nautobot_golden_config_extension_yang.preflight import preflight
from nautobot_golden_config_extension_yang.verification import probe_schema_set

name = "Golden Config – YANG"  # pylint: disable=invalid-name


class DiscoverSchemas(Job):
    """Discover the YANG modules devices advertise and bind them to their software versions."""

    devices = MultiObjectVar(model=Device, required=False, description="Devices to discover.")
    software_versions = MultiObjectVar(
        model=SoftwareVersion, required=False, description="Discover one device of each of these versions."
    )
    force = BooleanVar(default=False, description="Re-fetch and recompile even when the module set is already stored.")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover YANG Schemas"
        description = (
            "Read each software version's YANG module set over NETCONF and gNMI from one representative device, "
            "compile the control catalog's modules, and bind the result to the version. Read-only toward devices."
        )
        has_sensitive_variables = False

    def run(self, *, devices=None, software_versions=None, force=False):  # pylint: disable=arguments-differ
        """Discover a representative device per selected software version."""
        if not devices and not software_versions:
            self.fail("Select devices or software versions.")
            return
        selected = Device.objects.restrict(self.user, "view").filter(
            Q(pk__in=[device.pk for device in devices or []]) | Q(software_version__in=list(software_versions or []))
        )
        representatives = representative_devices(selected)
        if not representatives:
            self.fail("No selected device has a software version, a primary IP and a platform network driver.")
            return
        discovery = SchemaDiscovery(self.logger, force=force)
        failed = []
        for device in representatives:
            self.logger.info("Discovering %s (%s).", device, device.software_version, extra={"object": device})
            outcomes = discovery.run(device)
            if not any(outcome.schema_set for outcome in outcomes):
                failed.append(device)
        if failed:
            self.fail(f"No protocol worked for {', '.join(str(device) for device in failed)}.")


class VerifyTrackedPaths(Job):
    """Read each tracked path from a device and record whether it holds data."""

    software_versions = MultiObjectVar(model=SoftwareVersion, description="Verify these versions' tracked paths.")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Verify YANG Tracked Paths"
        description = (
            "For each software version, read every tracked path over each bound protocol from one representative "
            "device and mark it verified, empty or error. Read-only toward devices."
        )
        has_sensitive_variables = False

    def run(self, *, software_versions):  # pylint: disable=arguments-differ
        """Probe one representative device per software version."""
        devices = Device.objects.restrict(self.user, "view").filter(software_version__in=list(software_versions))
        representatives = representative_devices(devices)
        if not representatives:
            self.fail("No device of these versions has a primary IP and a platform network driver.")
            return
        for device in representatives:
            bindings = SchemaBinding.objects.filter(software_version=device.software_version).filter(
                Q(device_type__isnull=True) | Q(device_type=device.device_type)
            )
            for binding in bindings.select_related("schema_set"):
                results = probe_schema_set(binding.schema_set, device)
                self.logger.info(
                    "%s on %s: %s.",
                    binding.schema_set,
                    device,
                    ", ".join(f"{count} {status}" for status, count in sorted(results.items())) or "no tracked paths",
                    extra={"object": binding.schema_set},
                )


class PreflightIntended(Job):
    """Validate devices' intended data against the schema of the release they will move to."""

    devices = MultiObjectVar(model=Device, description="Devices whose intended data to validate.")
    target_software_version = ObjectVar(
        model=SoftwareVersion, description="Release to validate against; it must have a discovered schema set."
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Pre-flight YANG Intended Data"
        description = (
            "Validate each device's Golden Config intended data (RFC 7951 JSON) against the target release's "
            "schema set. Members of modules outside the schema set are reported as out of scope. No device access."
        )
        has_sensitive_variables = False

    def run(self, *, devices, target_software_version):  # pylint: disable=arguments-differ
        """Validate every device's intended data; fail if any member is invalid."""
        failed = False
        bindings = {
            binding.protocol: binding.schema_set
            for binding in SchemaBinding.objects.filter(
                software_version=target_software_version, device_type__isnull=True
            ).select_related("schema_set")
        }
        if not bindings:
            self.fail(f"{target_software_version} has no schema set. Run Discover YANG Schemas for it first.")
            return
        setting = YangPlatformSetting.objects.filter(platform=target_software_version.platform).first()
        protocol = setting.default_protocol if setting and setting.default_protocol in bindings else sorted(bindings)[0]
        schema_set = bindings[protocol]
        devices = Device.objects.restrict(self.user, "view").filter(pk__in=[device.pk for device in devices])
        intended = dict(GoldenConfig.objects.filter(device__in=devices).values_list("device", "intended_config"))
        with compile_schema_set(schema_set) as compiled:
            for device in devices.order_by("name"):
                if not intended.get(device.pk):
                    self.logger.warning("No intended configuration.", extra={"object": device})
                    continue
                try:
                    result = preflight(intended[device.pk], compiled)
                except ValueError as error:
                    self.logger.warning("Intended data is not RFC 7951 JSON: %s", error, extra={"object": device})
                    continue
                for member, errors in result.errors.items():
                    failed = True
                    for error in errors:
                        self.logger.error("%s: %s", member, error, extra={"object": device})
                self.logger.info(
                    "Validated %s against %s; out of scope: %s.",
                    ", ".join(result.validated) or "nothing",
                    schema_set,
                    ", ".join(result.out_of_scope) or "none",
                    extra={"object": device},
                )
        if failed:
            self.fail(f"Intended data is not valid for {target_software_version}.")


jobs = [DiscoverSchemas, VerifyTrackedPaths, PreflightIntended]
register_jobs(*jobs)
