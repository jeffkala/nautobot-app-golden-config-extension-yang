"""Jobs for nautobot_golden_config_extension_yang."""

from django.db.models import Q
from nautobot.apps.jobs import BooleanVar, Job, MultiObjectVar, register_jobs
from nautobot.dcim.models import Device, SoftwareVersion

from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, representative_devices

name = "Golden Config – YANG"  # pylint: disable=invalid-name


class DiscoverSchemas(Job):
    """Discover each software version's YANG schema from one of its devices."""

    devices = MultiObjectVar(model=Device, required=False, description="Devices to discover.")
    software_versions = MultiObjectVar(
        model=SoftwareVersion, required=False, description="Discover one device of each of these versions."
    )
    force = BooleanVar(default=False, description="Re-fetch and recompile even when the modules are unchanged.")
    per_device_type = BooleanVar(
        default=False,
        description="Discover one device per device type of each version, for hardware whose YANG deviations differ.",
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover YANG Schemas"
        description = (
            "For each software version, ask one device which YANG protocols answer, read its module inventory over "
            "the preferred one, compile the modules the catalog and the platform's rules need, and read each rule "
            "path once to record whether the device has data there. Read-only toward devices."
        )
        has_sensitive_variables = False

    def run(  # pylint: disable=arguments-differ
        self, *, devices=None, software_versions=None, force=False, per_device_type=False
    ):
        """Discover a representative device per selected software version."""
        if not devices and not software_versions:
            self.fail("Select devices or software versions.")
            return
        selected = Device.objects.restrict(self.user, "view").filter(
            Q(pk__in=[device.pk for device in devices or []]) | Q(software_version__in=list(software_versions or []))
        )
        representatives = representative_devices(selected, per_device_type)
        if not representatives:
            self.fail("No selected device has a software version, a primary IP and a platform network driver.")
            return
        discovery = SchemaDiscovery(self.logger, force=force, per_device_type=per_device_type)
        failed = []
        for device in representatives:
            self.logger.info("Discovering %s (%s).", device, device.software_version, extra={"object": device})
            if discovery.run(device).schema is None:
                failed.append(device)
        if failed:
            self.fail(f"Discovery failed for {', '.join(str(device) for device in failed)}.")


jobs = [DiscoverSchemas]
register_jobs(*jobs)
