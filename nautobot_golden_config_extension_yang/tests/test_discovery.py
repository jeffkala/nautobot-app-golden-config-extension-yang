"""Test schema discovery with in-memory adapters and small YANG modules."""

import copy
from unittest import mock

from django.conf import settings
from django.test import override_settings
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Device, Platform, SoftwareVersion

from nautobot_golden_config_extension_yang import choices, models, rules
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, open_adapter, representative_devices
from nautobot_golden_config_extension_yang.rules import YangSetupError
from nautobot_golden_config_extension_yang.tests import fixtures

STATUS = choices.PathStatusChoices


class SchemaDiscoveryTest(TestCase):
    """Discovery stores one schema per software version over the preferred protocol and verifies the rule paths."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices = fixtures.create_lab_devices()
        fixtures.lab_rule(cls.platform, "ntp", fixtures.NTP)
        fixtures.lab_rule(cls.platform, "system", fixtures.HOSTNAME, fixtures.BANNER)

    def test_stores_compiles_and_verifies_over_the_preferred_protocol(self):
        data = copy.deepcopy(fixtures.DEVICE_DATA)
        del data["lab-sys:system"]["ntp"]
        outcome = fixtures.discover(self.devices[0], data=data)
        yang_schema = outcome.schema
        self.assertTrue(outcome.created)
        self.assertEqual(outcome.answered, ["gnmi", "netconf"])
        self.assertIn("connection refused", outcome.errors["restconf"])
        self.assertEqual(yang_schema.software_version, self.devices[0].software_version)
        self.assertEqual((yang_schema.protocol, yang_schema.protocols), ("gnmi", ["gnmi", "netconf"]))
        self.assertEqual(yang_schema.compile_status, choices.CompileStatusChoices.OK, yang_schema.compile_log)
        self.assertIn("used those NETCONF reported", yang_schema.compile_log)
        self.assertEqual({name for name, _, _ in yang_schema.module_keys}, {"lab-types", "lab-sys", "lab-dev"})
        # The import-only revision stays in the inventory without a source.
        self.assertIn(
            {"name": "lab-types", "revision": "2019-01-01", "features": [], "deviations": [], "import_only": True},
            yang_schema.modules,
        )
        self.assertEqual(
            {path: entry["status"] for path, entry in yang_schema.path_status.items()},
            {fixtures.HOSTNAME: STATUS.VERIFIED, fixtures.NTP: STATUS.EMPTY, fixtures.BANNER: STATUS.NOT_IN_SCHEMA},
        )
        self.assertEqual(yang_schema.path_status[fixtures.NTP]["kind"], "container")

    def test_unchanged_inventory_reuses_the_schema(self):
        first = fixtures.discover(self.devices[1])
        second = fixtures.discover(self.devices[2])
        forced = fixtures.discover(self.devices[2], force=True)
        self.assertTrue(first.created)
        self.assertFalse(second.created)
        self.assertFalse(forced.created)
        self.assertEqual(second.schema.pk, first.schema.pk)
        self.assertEqual(forced.schema.pk, first.schema.pk)
        self.assertEqual(second.schema.discovered_from, self.devices[2])
        self.assertEqual(models.YangSchema.objects.count(), 1)

    def test_per_device_type_schema_is_used_over_the_general_one(self):
        device = self.devices[0]
        general = fixtures.discover(device).schema
        specific = fixtures.discover(device, per_device_type=True).schema
        self.assertIsNone(general.device_type)
        self.assertEqual(specific.device_type, device.device_type)
        self.assertNotEqual(specific.pk, general.pk)
        self.assertEqual(rules.device_schema(device), specific)

    def test_every_served_module_is_stored_with_its_config_paths(self):
        sources = fixtures.lab_sources(**{"lab-extra": fixtures.EXTRA})
        yang_schema = fixtures.discover(self.devices[0], sources).schema
        # No rule uses lab-extra; it is stored because the device serves it.
        self.assertIn("lab-extra", {name for name, _, _ in yang_schema.module_keys})
        rows = {row.path: row for row in yang_schema.paths.all()}
        self.assertEqual(
            (rows["lab-extra:extra/motd"].kind, rows["lab-extra:extra/motd"].module), ("leaf", "lab-extra")
        )
        self.assertEqual(rows[fixtures.HOSTNAME].type, "name (string)")
        self.assertEqual(
            rows["lab-sys:system/ntp/server/prefer"].description, "Use this server first when several are reachable."
        )
        # State nodes and nodes a deviation removes are not config paths.
        self.assertNotIn("lab-extra:extra/uptime", rows)
        self.assertNotIn("lab-sys:system/ntp/server/key-id", rows)
        # Each node hangs under the node it is inside, named with its module only where the module changes.
        self.assertIsNone(rows["lab-sys:system"].parent)
        self.assertEqual(rows[fixtures.HOSTNAME].parent, rows["lab-sys:system"])
        self.assertEqual(
            (rows["lab-sys:system"].node_name, rows[fixtures.HOSTNAME].node_name), ("lab-sys:system", "hostname")
        )

    def test_new_rule_path_is_read_without_fetching_again(self):
        sources = fixtures.lab_sources(**{"lab-extra": fixtures.EXTRA})
        first = fixtures.discover(self.devices[0], sources).schema
        fixtures.lab_rule(self.platform, "motd", "lab-extra:extra")
        second = fixtures.discover(self.devices[0], sources)
        self.assertFalse(second.created)
        self.assertEqual(second.schema.fingerprint, first.fingerprint)
        self.assertEqual(second.schema.path_status["lab-extra:extra"]["status"], STATUS.EMPTY)

    def test_schema_without_paths_is_rebuilt(self):
        yang_schema = fixtures.discover(self.devices[0]).schema
        yang_schema.paths.all().delete()
        rebuilt = fixtures.discover(self.devices[0]).schema
        self.assertEqual(rebuilt.pk, yang_schema.pk)
        self.assertTrue(rebuilt.paths.filter(path=fixtures.HOSTNAME).exists())

    def test_new_release_replaces_the_paths(self):
        fixtures.discover(self.devices[0])
        yang_schema = fixtures.discover(self.devices[0], fixtures.lab_sources(fixtures.SYSTEM_V2)).schema
        self.assertTrue(yang_schema.paths.filter(path=fixtures.BANNER).exists())
        self.assertEqual(yang_schema.paths.filter(path=fixtures.HOSTNAME).count(), 1)

    def test_malformed_rule_path_is_skipped(self):
        fixtures.lab_rule(self.platform, "broken", "lab-sys:system/ntp[")
        outcome = fixtures.discover(self.devices[0])
        self.assertIsNotNone(outcome.schema, outcome.errors)
        self.assertNotIn("lab-sys:system/ntp[", outcome.schema.path_status)
        self.assertEqual(outcome.schema.path_status[fixtures.NTP]["status"], STATUS.VERIFIED)

    def test_gnmi_without_netconf_compiles_from_stored_sources(self):
        # NETCONF stores the sources first; gNMI cannot fetch them, so discovery uses the stored ones.
        fixtures.discover(self.devices[0], failing=("gnmi", "restconf"))
        yang_schema = fixtures.discover(self.devices[0], failing=("netconf", "restconf")).schema
        self.assertEqual(yang_schema.protocol, choices.ProtocolChoices.GNMI)
        self.assertIn("compiled without them", yang_schema.compile_log)
        self.assertEqual({name for name, _, _ in yang_schema.module_keys}, {"lab-types", "lab-sys", "lab-dev"})

    def test_no_protocol_answering_stores_nothing(self):
        outcome = fixtures.discover(self.devices[0], failing=("gnmi", "netconf", "restconf"))
        self.assertIsNone(outcome.schema)
        self.assertEqual(set(outcome.errors), {"gnmi", "netconf", "restconf"})
        self.assertFalse(models.YangSchema.objects.exists())

    def test_failure_while_storing_leaves_nothing_behind(self):
        with mock.patch.object(SchemaDiscovery, "_verify", side_effect=RuntimeError("read failed")):
            outcome = fixtures.discover(self.devices[0])
        self.assertIsNone(outcome.schema)
        self.assertEqual(outcome.errors["gnmi"], "read failed")
        self.assertFalse(models.YangSchema.objects.exists())
        self.assertFalse(models.YangModule.objects.exists())
        self.assertFalse(models.YangPath.objects.exists())

    def test_missing_import_is_recorded(self):
        sources = fixtures.lab_sources()
        del sources["lab-types"]
        yang_schema = fixtures.discover(self.devices[0], sources).schema
        self.assertEqual(yang_schema.compile_status, choices.CompileStatusChoices.MISSING_IMPORTS)
        self.assertEqual(yang_schema.missing_imports, ["lab-types"])

    def test_advertised_module_without_a_source_is_left_out(self):
        yang_schema = fixtures.discover(self.devices[0], fixtures.lab_sources(**{"lab-tools": None})).schema
        self.assertEqual(yang_schema.compile_status, choices.CompileStatusChoices.OK, yang_schema.compile_log)
        self.assertEqual(yang_schema.missing_imports, [])
        self.assertIn("1 advertised module without a source the device serves was left out", yang_schema.compile_log)
        self.assertIn("`lab-tools`", yang_schema.compile_log)
        self.assertTrue(yang_schema.paths.filter(path=fixtures.HOSTNAME).exists())

    def test_schema_with_a_rejected_vendor_module_is_partial(self):
        bad = (
            'module lab-bad { namespace "urn:lab:bad"; prefix bad; import lab-sys { prefix sys; } revision 2024-01-01; '
            'augment "/sys:system/sys:nope" { leaf extra { type string; } } }'
        )
        yang_schema = fixtures.discover(self.devices[0], fixtures.lab_sources(**{"lab-bad": bad})).schema
        self.assertEqual(yang_schema.compile_status, choices.CompileStatusChoices.PARTIAL, yang_schema.compile_log)
        self.assertIn("lab-bad: ", yang_schema.compile_log)
        self.assertTrue(yang_schema.paths.filter(path=fixtures.HOSTNAME).exists())

    def test_known_revision_is_not_fetched_again(self):
        fixtures.discover(self.devices[0])
        changed = fixtures.lab_sources(fixtures.SYSTEM.replace("uint8", "uint16"))
        yang_schema = fixtures.discover(self.devices[1], changed).schema
        self.assertEqual(models.YangModule.objects.filter(name="lab-sys").count(), 1)
        self.assertNotIn("has the same revision", yang_schema.compile_log)

    def test_another_platforms_source_of_the_same_revision_is_fetched_again(self):
        fixtures.discover(self.devices[0])
        other = self.devices[1]
        other.platform = Platform.objects.create(name="Other OS", network_driver=other.platform.network_driver)
        other.software_version = SoftwareVersion.objects.create(
            platform=other.platform, version="9.0", status=other.software_version.status
        )
        other.save()
        changed = fixtures.lab_sources(fixtures.SYSTEM.replace("uint8", "uint16"))
        yang_schema = fixtures.discover(other, changed).schema
        self.assertEqual(models.YangModule.objects.filter(name="lab-sys", revision="2024-01-01").count(), 2)
        stored = {entry["name"]: entry["sha256"] for entry in yang_schema.modules if "sha256" in entry}
        self.assertEqual(models.YangModule.objects.get(sha256=stored["lab-sys"]).source, changed["lab-sys"])

    def test_force_flags_same_revision_with_different_source(self):
        fixtures.discover(self.devices[0])
        changed = fixtures.lab_sources(fixtures.SYSTEM.replace("uint8", "uint16"))
        yang_schema = fixtures.discover(self.devices[1], changed, force=True).schema
        self.assertIn(
            "`lab-sys` (2024-01-01) has the same revision as a stored module but a different source.",
            yang_schema.compile_log,
        )
        self.assertEqual(models.YangModule.objects.filter(name="lab-sys", revision="2024-01-01").count(), 2)

    def test_representative_device_per_software_version(self):
        unreachable = self.devices[0]
        unreachable.primary_ip4 = None
        unreachable.save()
        chosen = representative_devices(Device.objects.all())
        self.assertEqual([device.name for device in chosen], ["lab1"])


def _nornir_settings(**overrides):
    plugins_config = copy.deepcopy(settings.PLUGINS_CONFIG)
    plugins_config["nautobot_plugin_nornir"].pop("connection_options", None)
    plugins_config["nautobot_plugin_nornir"].update(overrides)
    return override_settings(PLUGINS_CONFIG=plugins_config)


GNMI_ON = {"gnmi": {"extras": {"verify": True, "ca_file": "/certs/ca.pem"}}}
NETCONF_ON = {"netconf": {"extras": {"hostkey_verify": True, "known_hosts_file": "/ssh/known_hosts"}}}


@mock.patch("nautobot_golden_config_extension_yang.discovery.device_credentials", return_value=("user", "pass"))
class OpenAdapterVerificationTest(TestCase):
    """Device verification comes from nautobot-plugin-nornir connection options, off unless they turn it on."""

    def setUp(self):
        self.device = mock.Mock(primary_ip4=mock.Mock(host="192.0.2.1"))
        self.device.get_config_context.return_value = {}

    def _open(self, protocol):
        return open_adapter(self.device, protocol)

    def test_verification_is_off_by_default(self, _credentials):
        with _nornir_settings(use_config_context={"connection_options": True}):
            gnmi = self._open(choices.ProtocolChoices.GNMI)
            netconf = self._open(choices.ProtocolChoices.NETCONF)
            restconf = self._open(choices.ProtocolChoices.RESTCONF)
        self.assertFalse(gnmi.verify)
        self.assertFalse(netconf._connect_args["hostkey_verify"])  # pylint: disable=protected-access
        self.assertFalse(restconf._context.check_hostname)  # pylint: disable=protected-access

    def test_global_connection_options_turn_verification_on(self, _credentials):
        with _nornir_settings(connection_options={**GNMI_ON, **NETCONF_ON}):
            gnmi = self._open(choices.ProtocolChoices.GNMI)
            netconf = self._open(choices.ProtocolChoices.NETCONF)
        self.assertTrue(gnmi.verify)
        self.assertEqual(gnmi.ca_file, "/certs/ca.pem")
        self.assertTrue(netconf._connect_args["hostkey_verify"])  # pylint: disable=protected-access
        self.assertEqual(netconf._known_hosts_file, "/ssh/known_hosts")  # pylint: disable=protected-access

    def test_device_config_context_turns_verification_on(self, _credentials):
        self.device.get_config_context.return_value = {"nautobot_plugin_nornir": {"connection_options": GNMI_ON}}
        with _nornir_settings(use_config_context={"connection_options": True}):
            gnmi = self._open(choices.ProtocolChoices.GNMI)
            netconf = self._open(choices.ProtocolChoices.NETCONF)
        self.assertTrue(gnmi.verify)
        self.assertFalse(netconf._connect_args["hostkey_verify"])  # pylint: disable=protected-access

    def test_config_context_replaces_the_global_protocol_entry(self, _credentials):
        self.device.get_config_context.return_value = {
            "nautobot_plugin_nornir": {"connection_options": {"gnmi": {"extras": {"verify": False}}}}
        }
        with _nornir_settings(connection_options=GNMI_ON, use_config_context={"connection_options": True}):
            gnmi = self._open(choices.ProtocolChoices.GNMI)
        self.assertFalse(gnmi.verify)

    def test_config_context_is_ignored_unless_enabled(self, _credentials):
        self.device.get_config_context.return_value = {"nautobot_plugin_nornir": {"connection_options": GNMI_ON}}
        with _nornir_settings(use_config_context={"connection_options": False}):
            gnmi = self._open(choices.ProtocolChoices.GNMI)
        self.assertFalse(gnmi.verify)

    def test_unknown_option_is_a_setup_error(self, _credentials):
        with _nornir_settings(connection_options={"gnmi": {"extras": {"skip_verify": True}}}):
            with self.assertRaisesRegex(YangSetupError, "Unknown gnmi connection option .*: skip_verify"):
                self._open(choices.ProtocolChoices.GNMI)
