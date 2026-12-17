import os
import unittest

from yang_adapters import schema
from yang_adapters.adapters import NetconfAdapter

from tests.integration import NETCONF_TRUST

LAB_NODES = {"25.10.5": "172.24.24.11", "26.7.2": "172.24.24.12"}
# Reviewed SR Linux catalog paths (nautobot_golden_config_extension_yang/catalog/controls.yml).
CATALOG_PATHS = (
    "openconfig-system:system/ssh-server/config/enable",
    "openconfig-system:system/ssh-server/config/timeout",
    "srl_nokia-system:system/srl_nokia-aaa:aaa/authentication/password/lockout-policy/attempts",
    "openconfig-system:system/aaa/authentication/config/authentication-method",
    "openconfig-system:system/aaa/server-groups",
    "openconfig-system:system/aaa/authentication/users",
    "openconfig-system:system/config/login-banner",
    "openconfig-system:system/ntp/servers",
    "openconfig-system:system/ntp/ntp-keys",
    "openconfig-system:system/logging/remote-servers",
    "srl_nokia-system:system/srl_nokia-logging:logging/buffer",
    "srl_nokia-system:system/srl_nokia-system-snmp:snmp/access-group",
    "srl_nokia-system:system/srl_nokia-json-rpc:json-rpc-server/network-instance/http/admin-state",
    "srl_nokia-system:system/srl_nokia-aaa:aaa/authentication/idle-timeout",
)


def _path_modules(path):
    return {node.partition(":")[0] for node in path.split("/") if ":" in node}


def compile_catalog_scope(host, credentials):
    """Fetch in-scope sources over NETCONF and compile them as the device runs them."""
    with NetconfAdapter(host, *credentials, **NETCONF_TRUST) as adapter:
        modules = {module.name: module for module in adapter.discover().modules}
        roots = set().union(*(_path_modules(path) for path in CATALOG_PATHS))
        roots |= {deviation for name in roots for deviation in modules[name].deviations}
        sources, missing = schema.closure(roots, lambda name: adapter.fetch_schema(name, None))
    reported = {feature for module in modules.values() for feature in module.features}
    return schema.compile_modules(sources, dict.fromkeys(sources, reported)), missing


@unittest.skipUnless(os.getenv("GC_EXTENSION_YANG_LAB") == "1", "Set GC_EXTENSION_YANG_LAB=1 to run lab tests.")
class LabSchemaTest(unittest.TestCase):
    """Compile the catalog's modules from both SR Linux releases."""

    @classmethod
    def setUpClass(cls):
        credentials = (os.environ["NAUTOBOT_YANG_LAB_USERNAME"], os.environ["NAUTOBOT_YANG_LAB_PASSWORD"])
        cls.compiled = {}
        for version, host in LAB_NODES.items():
            cls.compiled[version], missing = compile_catalog_scope(host, credentials)
            cls.missing = missing

    @classmethod
    def tearDownClass(cls):
        for compiled in cls.compiled.values():
            compiled.close()

    def test_compiles_with_vendor_deviations(self):
        for version, compiled in self.compiled.items():
            with self.subTest(version=version):
                self.assertTrue(compiled.ok, (compiled.missing, compiled.errors))
                self.assertIn("openconfig-srl-deviations", compiled.implemented)

    def test_catalog_paths_on_each_release(self):
        missing = {
            version: [path for path in CATALOG_PATHS if path not in compiled.index()]
            for version, compiled in self.compiled.items()
        }
        # The catalog was mapped on 26.7.2; 25.10.5 deviates OpenConfig NTP keys as not supported.
        self.assertEqual(missing, {"26.7.2": [], "25.10.5": ["openconfig-system:system/ntp/ntp-keys"]})

    def test_upgrade_impact_on_catalog_paths(self):
        old = self.compiled["25.10.5"].paths_under(CATALOG_PATHS)
        new = self.compiled["26.7.2"].paths_under(CATALOG_PATHS)
        changes = {(change.path, change.change) for change in schema.compare(old, new)}
        self.assertIn(("openconfig-system:system/ntp/ntp-keys", "added"), changes)
        self.assertIn(("openconfig-system:system/ntp/servers/server/config/key-id", "added"), changes)

    def test_validate_live_config_subset(self):
        compiled = self.compiled["26.7.2"]
        self.assertEqual(
            compiled.validate({"openconfig-system:system": {"config": {"login-banner": "Authorized"}}}), []
        )
        self.assertTrue(
            compiled.validate({"openconfig-system:system": {"ssh-server": {"config": {"timeout": "soon"}}}})
        )
