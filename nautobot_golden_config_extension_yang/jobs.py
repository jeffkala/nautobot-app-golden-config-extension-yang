"""Jobs for nautobot_golden_config_extension_yang."""

from django.db.models import Q
from nautobot.apps.jobs import BooleanVar, Job, MultiObjectVar, register_jobs
from nautobot.dcim.models import Device, SoftwareVersion

from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, representative_devices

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


jobs = [DiscoverSchemas]
register_jobs(*jobs)
