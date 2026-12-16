"""Test verification probes with an in-memory adapter."""

import json

from nautobot.apps.testing import TestCase
from yang_adapters.adapters.base import RawResponse

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.verification import probe_schema_set

REPLIES = {
    "lab-sys:system/hostname": {"update": [{"path": "system/hostname", "val": "lab0"}]},
    "lab-sys:system/ntp/server": {"update": [{"path": "system/ntp/server", "val": {}}]},
}


class ProbeAdapter:
    """Answers gNMI Get from `REPLIES`; other paths are rejected; `refuse` fails the connection."""

    def __init__(self, refuse=False):
        self.refuse = refuse

    def __enter__(self):
        if self.refuse:
            raise ConnectionError("connection refused")
        return self

    def __exit__(self, *exc_info):
        pass

    def get_config(self, paths):
        """Return the canned reply for the one requested path."""
        if paths[0] not in REPLIES:
            raise ValueError(f"unknown path {paths[0]}")
        return RawResponse("json_ietf", json.dumps({"notification": [REPLIES[paths[0]]]}).encode())


class ProbeSchemaSetTest(TestCase):
    """Each tracked path gets a status from one Get."""

    @classmethod
    def setUpTestData(cls):
        _, devices = fixtures.create_lab_devices()
        cls.device = devices[0]
        cls.schema_set = models.SchemaSet.objects.create(
            fingerprint="a" * 64, inventory_fingerprint="a" * 64, protocol=choices.ProtocolChoices.GNMI
        )
        for path in ("lab-sys:system/hostname", "lab-sys:system/ntp/server", "lab-sys:system/missing"):
            models.TrackedPath.objects.create(schema_set=cls.schema_set, canonical_path=path, node_kind="leaf")

    def statuses(self):
        """Status by tracked path."""
        return dict(self.schema_set.tracked_paths.values_list("canonical_path", "status"))

    def test_each_path_gets_a_status(self):
        results = probe_schema_set(
            self.schema_set, self.device, adapter_factory=lambda device, protocol: ProbeAdapter()
        )
        self.assertEqual(
            self.statuses(),
            {
                "lab-sys:system/hostname": "verified",
                "lab-sys:system/ntp/server": "empty",
                "lab-sys:system/missing": "error",
            },
        )
        self.assertEqual(results, {"verified": 1, "empty": 1, "error": 1})
        missing = self.schema_set.tracked_paths.get(canonical_path="lab-sys:system/missing")
        self.assertIn("unknown path", missing.detail)
        self.assertIsNotNone(missing.last_checked)

    def test_connection_failure_marks_every_path(self):
        probe_schema_set(self.schema_set, self.device, adapter_factory=lambda device, protocol: ProbeAdapter(True))
        self.assertEqual(set(self.statuses().values()), {"error"})
        self.assertEqual(set(self.schema_set.tracked_paths.values_list("detail", flat=True)), {"connection refused"})
