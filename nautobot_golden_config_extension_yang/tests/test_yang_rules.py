"""Test structured backups (`get_yang_config`) and normalized compliance for Golden Config `yang` rules."""

import json
from types import SimpleNamespace
from unittest import mock

from nautobot.apps.testing import TestCase
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule
from yang_adapters.types import RawResponse

from nautobot_golden_config_extension_yang import compiled, models
from nautobot_golden_config_extension_yang.backup import collect_yang_config
from nautobot_golden_config_extension_yang.compliance import get_custom_compliance
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.dispatcher import NokiaSrlYang
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import DEVIATIONS, TYPES, factory

SYSTEM = """module lab-sys { yang-version 1.1; namespace "urn:lab:sys"; prefix sys;
  import lab-types { prefix t; } revision 2024-01-01;
  container system {
    leaf hostname { type t:name; }
    container ntp {
      leaf enabled { type boolean; default false; }
      list server { key address; leaf address { type string; } leaf key-id { type uint8; }
        leaf prefer { type boolean; default false; } } }
    container aaa { list user { key name; leaf name { type string; } leaf password { type string; } } }
    list acl-entry { key seq; ordered-by user; leaf seq { type uint32; } } } }"""
CATALOG = ["lab-sys:system/hostname", "lab-sys:system/ntp", "lab-sys:system/aaa", "lab-sys:system/acl-entry"]
NTP, AAA, ACL = (f"/restconf/data/lab-sys:system/{node}" for node in ("ntp", "aaa", "acl-entry"))
DEVICE_SYSTEM = {
    "hostname": "lab0",
    "ntp": {
        "enabled": True,
        "server": [{"address": "192.0.2.2", "prefer": False}, {"address": "192.0.2.1", "prefer": True}],
    },
    "aaa": {"user": [{"name": "admin", "password": "$6$hashed"}]},
    "acl-entry": [{"seq": 20}, {"seq": 10}],
}


class ConfigAdapter:
    """Serves `DEVICE_SYSTEM` over gNMI the way SR Linux does: the first path element unqualified."""

    def __init__(self, fail=False):
        self.fail = fail
        self.requests = []

    def __enter__(self):
        if self.fail:
            raise ConnectionError("connection refused")
        return self

    def __exit__(self, *exc_info):
        pass

    def get_config(self, paths):
        """One update with the whole `system` container."""
        self.requests.append(paths)
        reply = {"notification": [{"origin": "", "update": [{"path": "system", "val": DEVICE_SYSTEM}]}]}
        return RawResponse("json_ietf", json.dumps(reply).encode())


@mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG)
class YangRulesTest(TestCase):
    """Rules on a platform discovered from lab modules; the platform default protocol is gNMI."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, devices = fixtures.create_lab_devices()
        cls.device, cls.undiscovered = devices[0], devices[1]
        with mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG):
            SchemaDiscovery(
                adapter_factory=factory({"lab-types": TYPES, "lab-sys": SYSTEM, "lab-dev": DEVIATIONS})
            ).run(cls.device)
        cls.feature = ComplianceFeature.objects.create(name="ntp", slug="ntp")
        cls.ntp = fixtures.yang_rule(cls.feature, cls.platform, "lab-sys:system/ntp")
        cls.aaa = fixtures.yang_rule(
            ComplianceFeature.objects.create(name="aaa", slug="aaa"), cls.platform, "lab-sys:system/aaa"
        )
        cls.acl = fixtures.yang_rule(
            ComplianceFeature.objects.create(name="acl", slug="acl"), cls.platform, "lab-sys:system/acl-entry"
        )

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.adapter = ConfigAdapter()

    def backup(self, *paths, adapter=None):
        """Back up `paths` from the test device through `adapter` (default: the test's `ConfigAdapter`)."""
        return collect_yang_config(self.device, list(paths), adapter_factory=lambda *args: adapter or self.adapter)

    def check(self, rule, intended, actual=None, device=None):
        """Run custom compliance for `rule` with the backup of its path as the actual document."""
        if actual is None:
            actual = self.backup(rule.match_config.strip())["config"][rule.match_config.strip()]
        rule.refresh_from_db()
        return get_custom_compliance(
            SimpleNamespace(rule=rule, device=device or self.device, actual=actual, intended=intended)
        )

    def test_backup_is_normalized_and_masked(self, _catalog):
        result = self.backup(NTP, AAA, ACL)
        self.assertEqual(result["failed"], {})
        self.assertEqual(
            result["config"],
            {
                # Sorted by key, default `prefer false` left out; key-id is deviated away but was not set anyway.
                NTP: {
                    "lab-sys:ntp": {
                        "enabled": True,
                        "server": [{"address": "192.0.2.1", "prefer": True}, {"address": "192.0.2.2"}],
                    }
                },
                AAA: {"lab-sys:aaa": {"user": [{"name": "admin", "password": "<masked>"}]}},
                # ordered-by user: the device's order is kept.
                ACL: {"lab-sys:acl-entry": [{"seq": 20}, {"seq": 10}]},
            },
        )
        self.assertEqual(len(self.adapter.requests), 1, "one Get for all paths of one protocol")

    def test_backup_records_unreadable_paths_and_raises_when_nothing_was_read(self, _catalog):
        result = self.backup(NTP, "/restconf/data/lab-sys:system/missing=1")
        self.assertIn(NTP, result["config"])
        self.assertIn("is not in the schema", result["failed"]["/restconf/data/lab-sys:system/missing=1"])
        # A module outside the schema set fails instead of reading as empty.
        result = self.backup(NTP, "/restconf/data/lab-other:settings")
        self.assertIn("is not in the schema set", result["failed"]["/restconf/data/lab-other:settings"])
        with self.assertRaisesRegex(ConnectionError, "connection refused"):
            self.backup(NTP, AAA, adapter=ConfigAdapter(fail=True))

    def test_extension_settings_apply_to_backup(self, _catalog):
        models.YangRuleExtension.objects.create(
            compliance_rule=self.ntp, normalize_options={"strip_defaults": False}, ignore_paths=["server/prefer"]
        )
        document = self.backup(NTP)["config"][NTP]
        self.assertEqual(
            document, {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.1"}, {"address": "192.0.2.2"}]}}
        )

    def test_compliance_ignores_order_and_defaults(self, _catalog):
        intended = {
            "lab-sys:ntp": {
                "server": [{"address": "192.0.2.2", "prefer": False}, {"address": "192.0.2.1", "prefer": True}],
                "enabled": True,
            }
        }
        result = self.check(self.ntp, intended)
        self.assertTrue(result["compliance"], result)
        self.assertEqual(result["compliance_int"], 1)

    def test_compliance_reports_differences(self, _catalog):
        intended = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.1", "prefer": True}]}}
        result = self.check(self.ntp, intended)
        self.assertFalse(result["compliance"])
        self.assertTrue(result["extra"], result)

    def test_user_ordered_lists_compare_in_order(self, _catalog):
        self.assertFalse(self.check(self.acl, {"lab-sys:acl-entry": [{"seq": 10}, {"seq": 20}]})["compliance"])
        self.assertTrue(self.check(self.acl, {"lab-sys:acl-entry": [{"seq": 20}, {"seq": 10}]})["compliance"])

    def test_secrets_compare_presence_only(self, _catalog):
        set_password = {"lab-sys:aaa": {"user": [{"name": "admin", "password": "cleartext"}]}}
        no_password = {"lab-sys:aaa": {"user": [{"name": "admin"}]}}
        self.assertTrue(self.check(self.aaa, set_password)["compliance"])
        self.assertFalse(self.check(self.aaa, no_password)["compliance"])

    def test_invalid_intended_is_non_compliant_with_a_readable_reason(self, _catalog):
        result = self.check(self.ntp, {"lab-sys:ntp": {"enabled": "yes"}})
        self.assertFalse(result["compliance"])
        self.assertEqual(
            result["missing"],
            ["Intended data is not valid:", 'leaf `enabled` under `/system/ntp`: expected boolean, got "yes".'],
        )

    def test_device_without_a_schema_is_non_compliant_with_the_reason(self, _catalog):
        result = self.check(self.ntp, {}, actual={}, device=self.undiscovered)
        self.assertFalse(result["compliance"])
        self.assertIn("Run Discover YANG Schemas", result["missing"][0])

    def test_other_rule_types_use_golden_config(self, _catalog):
        rule = ComplianceRule.objects.create(
            feature=ComplianceFeature.objects.create(name="banner", slug="banner"),
            platform=self.platform,
            config_type=ComplianceRuleConfigTypeChoice.TYPE_CLI,
            match_config="banner",
        )
        obj = SimpleNamespace(rule=rule, device=self.device, actual="banner motd x", intended="banner motd x")
        self.assertTrue(get_custom_compliance(obj)["compliance"])

    def test_dispatcher_returns_the_backup_result(self, _catalog):
        task = SimpleNamespace(host="lab0")
        with mock.patch(
            "nautobot_golden_config_extension_yang.dispatcher.collect_yang_config",
            return_value={"config": {}, "failed": {}},
        ) as collect:
            result = NokiaSrlYang.get_yang_config(task, logger=None, obj=self.device, paths=[NTP])
        collect.assert_called_once_with(self.device, [NTP])
        self.assertEqual(result.result, {"config": {}, "failed": {}})
