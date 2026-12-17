"""Test schema discovery with in-memory adapters and small YANG modules."""

import copy
from unittest import mock

from django.conf import settings
from django.test import override_settings
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Device
from nautobot_golden_config.models import ComplianceFeature
from yang_adapters.types import DiscoveredModule, DiscoveredModules

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, open_adapter, representative_devices
from nautobot_golden_config_extension_yang.rules import YangSetupError
from nautobot_golden_config_extension_yang.tests import fixtures

TYPES = """module lab-types { yang-version 1.1; namespace "urn:lab:types"; prefix t; revision 2024-01-01;
  typedef name { type string { length "1..64"; } } }"""
SYSTEM_V1 = """module lab-sys { yang-version 1.1; namespace "urn:lab:sys"; prefix sys;
  import lab-types { prefix t; } revision 2024-01-01;
  container system { leaf hostname { type t:name; }
    container ntp { list server { key address; leaf address { type string; } leaf key-id { type uint8; } } } } }"""
SYSTEM_V2 = SYSTEM_V1.replace("revision 2024-01-01;", "revision 2025-01-01;").replace(
    "leaf hostname { type t:name; }", "leaf hostname { type t:name; } leaf login-banner { type string; }"
)
DEVIATIONS = """module lab-dev { yang-version 1.1; namespace "urn:lab:dev"; prefix dev;
  import lab-sys { prefix sys; } revision 2024-01-01;
  deviation "/sys:system/sys:ntp/sys:server/sys:key-id" { deviate not-supported; } }"""
UNUSED = """module lab-unused { yang-version 1.1; namespace "urn:lab:unused"; prefix u; revision 2020-01-01;
  container extra { leaf motd { type string; } } }"""
CATALOG = [
    "lab-sys:system/hostname",
    "lab-sys:system/login-banner",
    "lab-sys:system/ntp/server",
    "lab-sys:system/ntp/server/key-id",
]


class FakeAdapter:
    """Serves modules like SR Linux: NETCONF has source, features and deviations; gNMI has names only."""

    def __init__(self, protocol, sources, fail=False):
        self.protocol = protocol
        self.sources = sources
        self.fail = fail

    def __enter__(self):
        if self.fail:
            raise ConnectionError("connection refused")
        return self

    def __exit__(self, *exc_info):
        pass

    def discover(self):
        """Advertise the modules; gNMI has no deviations."""
        revisions = {name: source.split("revision ")[1][:10] for name, source in self.sources.items()}
        netconf = self.protocol == "netconf"
        modules = (
            DiscoveredModule("lab-types", revisions.get("lab-types", "2024-01-01")),
            DiscoveredModule("lab-sys", revisions["lab-sys"], deviations=("lab-dev",) if netconf else ()),
            DiscoveredModule("lab-dev", revisions["lab-dev"]),
            DiscoveredModule("lab-unused", "2020-01-01"),
            # SR Linux also lists an older revision of some modules for imports only.
            DiscoveredModule("lab-types", "2019-01-01", import_only=True),
        )
        return DiscoveredModules(protocol=self.protocol, modules=modules)

    def fetch_schema(self, name, revision):  # pylint: disable=unused-argument
        """Serve source over NETCONF only."""
        return self.sources.get(name) if self.protocol == "netconf" else None


def factory(sources, failing=("restconf",)):
    """Adapter factory for `SchemaDiscovery` serving `sources`; protocols in `failing` refuse connections.

    RESTCONF fails by default, as on the SR Linux lab, which has no RESTCONF server.
    """
    return lambda device, protocol: FakeAdapter(protocol, sources, fail=protocol in failing)


@mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG)
class SchemaDiscoveryTest(TestCase):
    """Discovery stores, compiles, binds and carries adoptions forward."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices = fixtures.create_lab_devices()

    @staticmethod
    def sources(system=SYSTEM_V1):
        """Module sources, with `system` as the lab-sys revision."""
        return {"lab-types": TYPES, "lab-sys": system, "lab-dev": DEVIATIONS}

    def discover(self, device, sources=None, failing=(), force=False):
        """Run discovery for `device`; return outcomes by protocol."""
        discovery = SchemaDiscovery(
            force=force, adapter_factory=factory(sources or self.sources(), ("restconf", *failing))
        )
        return {outcome.protocol: outcome for outcome in discovery.run(device)}

    def test_stores_compiles_and_binds_each_protocol(self, _catalog):
        outcomes = self.discover(self.devices[0])
        for protocol in ("netconf", "gnmi"):
            with self.subTest(protocol=protocol):
                schema_set = outcomes[protocol].schema_set
                self.assertEqual(schema_set.compile_status, choices.CompileStatusChoices.OK, schema_set.compile_log)
                self.assertEqual(schema_set.members.count(), 5)
                self.assertEqual(
                    set(schema_set.members.filter(in_scope=True).values_list("module__name", flat=True)),
                    {"lab-types", "lab-sys", "lab-dev"},
                )
                # The deviation removes key-id; login-banner is not in this revision.
                self.assertEqual(
                    set(schema_set.tracked_paths.values_list("canonical_path", flat=True)),
                    {"lab-sys:system/hostname", "lab-sys:system/ntp/server"},
                )
                self.assertTrue(
                    models.SchemaBinding.objects.filter(
                        software_version=self.devices[0].software_version, protocol=protocol, schema_set=schema_set
                    ).exists()
                )
                self.assertEqual(
                    set(schema_set.adoptions.values_list("module__name", "status")),
                    {("lab-sys", "discovered"), ("lab-dev", "discovered")},
                )
        self.assertIn("used those NETCONF reported", outcomes["gnmi"].schema_set.compile_log)
        self.assertEqual(models.YangModule.objects.get(name="lab-unused").source, "")
        self.assertEqual(self.platform.yang_setting.default_protocol, choices.ProtocolChoices.GNMI)

    def test_same_module_set_is_reused(self, _catalog):
        first = self.discover(self.devices[1])
        second = self.discover(self.devices[2])
        for protocol in ("netconf", "gnmi"):
            self.assertFalse(second[protocol].created)
            self.assertEqual(second[protocol].schema_set, first[protocol].schema_set)
        self.assertEqual(models.SchemaSet.objects.count(), 2)

    def test_force_rebuilds_in_place(self, _catalog):
        first = self.discover(self.devices[0])
        rebuilt = self.discover(self.devices[0], force=True)
        self.assertEqual(rebuilt["netconf"].schema_set.pk, first["netconf"].schema_set.pk)
        self.assertEqual(rebuilt["netconf"].schema_set.members.count(), 5)
        self.assertEqual(models.SchemaSet.objects.count(), 2)

    def test_rule_path_brings_its_module_into_scope(self, _catalog):
        sources = {**self.sources(), "lab-unused": UNUSED}
        first = self.discover(self.devices[0], sources)
        self.assertFalse(first["netconf"].schema_set.members.get(module__name="lab-unused").in_scope)
        feature = ComplianceFeature.objects.create(name="motd", slug="motd")
        fixtures.yang_rule(feature, self.platform, "lab-unused:extra")
        second = self.discover(self.devices[0], sources)
        for protocol in ("netconf", "gnmi"):
            with self.subTest(protocol=protocol):
                schema_set = second[protocol].schema_set
                self.assertNotEqual(schema_set, first[protocol].schema_set)
                self.assertTrue(schema_set.members.get(module__name="lab-unused").in_scope)
                self.assertTrue(schema_set.tracked_paths.filter(canonical_path="lab-unused:extra").exists())

    def test_failed_protocol_is_reported_and_default_uses_the_one_that_worked(self, _catalog):
        outcomes = self.discover(self.devices[0], failing=("gnmi",))
        self.assertIn("connection refused", outcomes["gnmi"].error)
        self.assertIsNone(outcomes["gnmi"].schema_set)
        self.assertEqual(self.platform.yang_setting.default_protocol, choices.ProtocolChoices.NETCONF)

    def test_gnmi_without_netconf_compiles_without_deviations(self, _catalog):
        self.discover(self.devices[0], failing=("gnmi",))
        outcomes = self.discover(self.devices[0], failing=("netconf",))
        schema_set = outcomes["gnmi"].schema_set
        self.assertIn("compiled without them", schema_set.compile_log)
        self.assertIn(
            "lab-sys:system/ntp/server/key-id", schema_set.tracked_paths.values_list("canonical_path", flat=True)
        )

    def test_import_only_revision_is_an_inventory_row(self, _catalog):
        schema_set = self.discover(self.devices[0], failing=("gnmi",))["netconf"].schema_set
        members = {
            (member.module.revision, member.is_import_only, member.in_scope)
            for member in schema_set.members.filter(module__name="lab-types")
        }
        self.assertEqual(members, {("2024-01-01", False, True), ("2019-01-01", True, False)})

    def test_failed_protocol_leaves_nothing_for_the_next(self, _catalog):
        with mock.patch.object(SchemaDiscovery, "_bind", side_effect=[RuntimeError("bind failed"), None]):
            outcomes = self.discover(self.devices[0])
        self.assertIsNone(outcomes["netconf"].schema_set)
        self.assertFalse(models.YangModule.objects.filter(name="lab-sys").exclude(source="").exists())
        # gNMI found no stored sources, because the NETCONF attempt was rolled back.
        self.assertEqual(outcomes["gnmi"].schema_set.compile_status, choices.CompileStatusChoices.MISSING_IMPORTS)
        self.assertFalse(outcomes["gnmi"].schema_set.members.filter(in_scope=True).exists())

    def test_user_override_is_kept(self, _catalog):
        models.YangPlatformSetting.objects.create(
            platform=self.platform, default_protocol=choices.ProtocolChoices.NETCONF, overridden=True
        )
        self.discover(self.devices[0])
        self.platform.yang_setting.refresh_from_db()
        self.assertEqual(self.platform.yang_setting.default_protocol, choices.ProtocolChoices.NETCONF)

    def test_missing_import_is_recorded(self, _catalog):
        sources = self.sources()
        del sources["lab-types"]
        schema_set = self.discover(self.devices[0], sources=sources, failing=("gnmi",))["netconf"].schema_set
        self.assertEqual(schema_set.compile_status, choices.CompileStatusChoices.MISSING_IMPORTS)
        self.assertEqual(schema_set.missing_imports, ["lab-types"])

    def test_same_revision_with_different_source_is_flagged(self, _catalog):
        self.discover(self.devices[0], failing=("gnmi",))
        changed = self.sources(SYSTEM_V1.replace("uint8", "uint16"))
        schema_set = self.discover(self.devices[1], sources=changed, failing=("gnmi",))["netconf"].schema_set
        self.assertIn("lab-sys@2024-01-01: same revision as a stored module, different source", schema_set.compile_log)
        self.assertEqual(models.YangModule.objects.filter(name="lab-sys", revision="2024-01-01").count(), 2)

    def test_adoptions_carry_forward_to_a_new_version(self, _catalog):
        old = self.discover(self.devices[0], failing=("gnmi",))["netconf"].schema_set
        old.adoptions.filter(module__name="lab-sys").update(status=choices.AdoptionStatusChoices.ADOPTED)
        old.adoptions.filter(module__name="lab-dev").update(status=choices.AdoptionStatusChoices.IGNORED)

        new = self.discover(self.devices[1], sources=self.sources(SYSTEM_V2), failing=("gnmi",))["netconf"].schema_set

        unchanged = new.adoptions.get(module__name="lab-dev")
        self.assertEqual(unchanged.status, choices.AdoptionStatusChoices.IGNORED)
        changed = new.adoptions.get(module__name="lab-sys")
        self.assertEqual(changed.status, choices.AdoptionStatusChoices.NEEDS_REVIEW)
        self.assertEqual(changed.review_detail["previous"], "lab-sys@2024-01-01")
        self.assertIn(
            {"path": "lab-sys:system/login-banner", "change": "added", "before": None, "after": "leaf"},
            changed.review_detail["changes"],
        )

    def test_representative_device_per_software_version(self, _catalog):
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
