"""Verification probes: read each tracked path from a device and record whether it holds data (SPEC 6.3)."""

from collections import Counter
from collections.abc import Callable

from django.utils import timezone
from nautobot.dcim.models import Device
from yang_adapters.probe import has_data

from nautobot_golden_config_extension_yang.choices import TrackedPathStatusChoices
from nautobot_golden_config_extension_yang.discovery import open_adapter
from nautobot_golden_config_extension_yang.models import SchemaSet


def probe_schema_set(
    schema_set: SchemaSet, device: Device, adapter_factory: Callable[[Device, str], object] = open_adapter
) -> Counter:
    """Read every tracked path of `schema_set` from `device` (config only) and store the result per path.

    Returns how many paths ended in each status.
    """
    tracked_paths = list(schema_set.tracked_paths.all())
    results = Counter()
    try:
        with adapter_factory(device, schema_set.protocol) as adapter:
            for tracked in tracked_paths:
                try:
                    response = adapter.get_config([tracked.canonical_path])
                    tracked.status = (
                        TrackedPathStatusChoices.VERIFIED if has_data(response) else TrackedPathStatusChoices.EMPTY
                    )
                    tracked.detail = ""
                # A path the device rejects is a result to record, not a reason to stop probing the others.
                except Exception as error:  # pylint: disable=broad-exception-caught
                    tracked.status, tracked.detail = TrackedPathStatusChoices.ERROR, str(error) or type(error).__name__
                tracked.last_checked = timezone.now()
                tracked.validated_save()
                results[tracked.status] += 1
    # Connection failures (gRPC, SSH) leave every path unread; record why on each.
    except Exception as error:  # pylint: disable=broad-exception-caught
        for tracked in tracked_paths:
            tracked.status, tracked.detail = TrackedPathStatusChoices.ERROR, str(error) or type(error).__name__
            tracked.last_checked = timezone.now()
            tracked.validated_save()
            results[tracked.status] += 1
    return results
