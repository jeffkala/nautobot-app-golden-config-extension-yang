"""Jobs for nautobot_golden_config_extension_yang."""

from django.db.models import Q
from nautobot.apps.jobs import BooleanVar, Job, JobButtonReceiver, MultiObjectVar, register_jobs
from nautobot.dcim.models import Device, SoftwareVersion

from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, representative_devices

name = "Golden Config – YANG"  # pylint: disable=invalid-name

DISCOVERY_DESCRIPTION = (
    "ask one device which YANG protocols answer, read its module inventory over the preferred one, store the source "
    "of every module it serves, compile the release and store its config paths, and read each rule and catalog path "
    "once to record whether the device has data there. Read-only toward devices."
)


def discover(job: Job, selected, *, force: bool = False, per_device_type: bool = False) -> None:
    """Discover a representative device of each software version among the `selected` devices, failing `job` on errors."""
    representatives = representative_devices(selected, per_device_type)
    if not representatives:
        job.fail("No selected device has a software version, a primary IP and a platform network driver.")
        return
    discovery = SchemaDiscovery(job.logger, force=force, per_device_type=per_device_type)
    failed = []
    for device in representatives:
        job.logger.info("Discovering %s (%s).", device, device.software_version, extra={"object": device})
        if discovery.run(device).schema is None:
            failed.append(device)
    if failed:
        job.fail(f"Discovery failed for {', '.join(str(device) for device in failed)}.")


class DiscoverSchemas(Job):
    """Discover each software version's YANG schema from one of its devices."""

    devices = MultiObjectVar(model=Device, required=False, description="Devices to discover.")
    software_versions = MultiObjectVar(
        model=SoftwareVersion, required=False, description="Discover one device of each of these versions."
    )
    force = BooleanVar(
        default=False,
        description=(
            "Fetch every module source again, even ones already stored with the same revision, and check them for "
            "changes without a new revision; recompile even when the modules are unchanged."
        ),
    )
    per_device_type = BooleanVar(
        default=False,
        description="Discover one device per device type of each version, for hardware whose YANG deviations differ.",
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover YANG Schemas"
        description = f"For each software version, {DISCOVERY_DESCRIPTION}"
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
        discover(self, selected, force=force, per_device_type=per_device_type)


class DiscoverThisVersion(JobButtonReceiver):
    """Discover the YANG schema of the software version whose page the job button is on (ADR-0048)."""

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover This Version"
        description = f"From the software version's page: {DISCOVERY_DESCRIPTION}"
        has_sensitive_variables = False

    def receive_job_button(self, obj):
        """Discover one device of the software version `obj`, chosen as the Discover YANG Schemas job chooses it."""
        if not isinstance(obj, SoftwareVersion):
            self.fail(f"{obj} is not a software version.")
            return
        discover(self, Device.objects.restrict(self.user, "view").filter(software_version=obj))


jobs = [DiscoverSchemas, DiscoverThisVersion]
register_jobs(*jobs)
