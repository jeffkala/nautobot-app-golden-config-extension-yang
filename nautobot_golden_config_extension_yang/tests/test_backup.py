"""Test YANG backups: one normalized, masked document per device, keyed by rule path."""

from nautobot.apps.testing import TestCase

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.rules import YangSetupError
from nautobot_golden_config_extension_yang.tests import fixtures


class CollectDocumentsTest(TestCase):
    """Release 1.0 lacks `login-banner`; 2.0 has it."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)

    def test_backup_is_keyed_by_path_normalized_and_masked(self):
        adapter = fixtures.LabAdapter("gnmi", {})
        documents, unsupported = collect_documents(self.devices[1], adapter_factory=lambda *args: adapter)
        self.assertEqual(unsupported, [])
        self.assertEqual(
            documents,
            {
                # Sorted by key, with the default `prefer false` left out.
                fixtures.NTP: {
                    "lab-sys:ntp": {
                        "enabled": True,
                        "server": [{"address": "192.0.2.1", "prefer": True}, {"address": "192.0.2.2"}],
                    }
                },
                fixtures.AAA: {"lab-sys:aaa": {"user": [{"name": "admin", "password": "<masked>"}]}},
                # ordered-by user: the device's order is kept.
                fixtures.ACL: {"lab-sys:acl-entry": [{"seq": 20}, {"seq": 10}]},
                fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"},
                fixtures.BANNER: {},
            },
        )
        self.assertEqual(len(adapter.requests), 1, "one read for every path")

    def test_paths_the_release_lacks_are_left_out(self):
        documents, unsupported = collect_documents(self.devices[0], adapter_factory=fixtures.adapter_factory())
        self.assertEqual(unsupported, [fixtures.BANNER])
        self.assertNotIn(fixtures.BANNER, documents)
        self.assertIn(fixtures.HOSTNAME, documents)

    def test_no_supported_path_or_no_schema_is_a_setup_error(self):
        for rule in self.rules.values():
            if rule.feature.slug != "system":
                rule.delete()
        self.rules["system"].match_config = fixtures.BANNER
        self.rules["system"].save()
        with self.assertRaisesRegex(YangSetupError, "None of the rule paths of Lab OS is in the YANG schema"):
            collect_documents(self.devices[0], adapter_factory=fixtures.adapter_factory())
        models.YangSchema.objects.all().delete()
        with self.assertRaisesRegex(YangSetupError, "has no YANG schema yet"):
            collect_documents(self.devices[0], adapter_factory=fixtures.adapter_factory())

    def test_device_read_error_fails_the_backup(self):
        with self.assertRaisesRegex(ConnectionError, "connection refused"):
            collect_documents(self.devices[0], adapter_factory=fixtures.adapter_factory(failing=("gnmi",)))
