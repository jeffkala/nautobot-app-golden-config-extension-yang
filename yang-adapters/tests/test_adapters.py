import gzip
import json
import unittest
from pathlib import Path
from unittest import mock

from ncclient.operations.rpc import RPCError
from yang_adapters.adapters import Adapter, GnmiAdapter, NetconfAdapter

from tests.test_discovery import HELLO, MODULES_STATE

FIXTURES = Path(__file__).parent / "fixtures" / "srlinux" / "26.7.2"


def _gnmi_client(capabilities=None, get=None):
    client = mock.MagicMock()
    client.__enter__.return_value = client
    client.capabilities.return_value = capabilities
    client.get.return_value = get
    return client


def _netconf_session(capabilities=(), get_xml="", get_config_xml=""):
    session = mock.MagicMock()
    session.__enter__.return_value = session
    session.server_capabilities = list(capabilities)
    session.get.return_value = mock.Mock(data_xml=get_xml)
    session.get_config.return_value = mock.Mock(data_xml=get_config_xml)
    return session


class TestGnmiAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = GnmiAdapter("192.0.2.1", "user", "pass")

    def test_is_adapter(self):
        self.assertIsInstance(self.adapter, Adapter)

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_discover(self, client_class):
        capabilities = json.loads((FIXTURES / "gnmi" / "capabilities.json").read_text())
        client_class.return_value = _gnmi_client(capabilities=capabilities)
        discovered = self.adapter.discover()
        self.assertEqual(discovered.protocol, "gnmi")
        self.assertEqual(len(discovered.modules), len(capabilities["supported_models"]))
        self.assertEqual(client_class.call_args.kwargs["target"], ("192.0.2.1", 57400))

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_get_config_one_request_per_origin(self, client_class):
        fixture = json.loads((FIXTURES / "gnmi" / "get_config_openconfig_system.json").read_text())
        client = client_class.return_value = _gnmi_client(get=fixture)
        response = self.adapter.get_config(
            [
                "openconfig-system:system/config/login-banner",
                "srl_nokia-system:system/srl_nokia-ntp:ntp",
                "openconfig-system:system/ntp",
            ]
        )
        self.assertEqual(
            client.get.call_args_list,
            [
                mock.call(
                    path=["openconfig:/system/config/login-banner", "openconfig:/system/ntp"],
                    datatype="config",
                    encoding="json_ietf",
                ),
                mock.call(path=["/system/ntp"], datatype="config", encoding="json_ietf"),
            ],
        )
        self.assertEqual(response.encoding, "json_ietf")
        self.assertEqual(
            [notification["origin"] for notification in json.loads(response.data)["notification"]],
            ["openconfig"] * len(fixture["notification"]) + [""] * len(fixture["notification"]),
        )

    def test_no_schema_source(self):
        self.assertIsNone(self.adapter.fetch_schema("openconfig-system", None))


class TestNetconfAdapter(unittest.TestCase):
    def setUp(self):
        self.adapter = NetconfAdapter("192.0.2.1", "user", "pass")
        self.yang_library = gzip.decompress((FIXTURES / "netconf" / "yang_library.xml.gz").read_bytes()).decode()

    def test_is_adapter(self):
        self.assertIsInstance(self.adapter, Adapter)

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_discover(self, connect):
        capabilities = json.loads((FIXTURES / "netconf" / "hello_capabilities.json").read_text())
        connect.return_value = _netconf_session(capabilities, get_xml=self.yang_library)
        discovered = self.adapter.discover()
        self.assertEqual(discovered.protocol, "netconf")
        self.assertIn("urn:ietf:params:netconf:capability:candidate:1.0", discovered.server_info["capabilities"])
        self.assertEqual(connect.call_args.kwargs["port"], 830)
        self.assertEqual(discovered.server_info["inventory"], "yang-library")

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_discover_falls_back_to_modules_state(self, connect):
        session = _netconf_session(["urn:ietf:params:netconf:base:1.1"])
        session.get.side_effect = [RPCError(mock.MagicMock()), mock.Mock(data_xml=MODULES_STATE.decode())]
        connect.return_value = session
        discovered = self.adapter.discover()
        self.assertEqual(discovered.server_info["inventory"], "modules-state")
        self.assertEqual(len(discovered.modules), 3)
        self.assertIn("modules-state", session.get.call_args.kwargs["filter"][1])

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_discover_falls_back_to_the_hello(self, connect):
        session = _netconf_session(HELLO)
        session.get.side_effect = RPCError(mock.MagicMock())
        connect.return_value = session
        discovered = self.adapter.discover()
        self.assertEqual(discovered.server_info["inventory"], "hello")
        self.assertIn("openconfig-interfaces", {module.name for module in discovered.modules})
        self.assertEqual(session.get.call_count, 2)
        # The namespaces for `get_config` filters come from the hello too.
        self.assertEqual(self.adapter._namespaces["openconfig-system"], "http://openconfig.net/yang/system")

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_discover_without_any_inventory_says_so(self, connect):
        session = _netconf_session(["urn:ietf:params:netconf:base:1.1"])
        session.get.side_effect = RPCError(mock.MagicMock())
        connect.return_value = session
        with self.assertRaisesRegex(ValueError, "neither /yang-library nor /modules-state"):
            self.adapter.discover()

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_get_config_discovers_namespaces_then_filters(self, connect):
        discovery_session = _netconf_session(get_xml=self.yang_library)
        config_session = _netconf_session(get_config_xml='<?xml version="1.0"?><data/>')
        connect.side_effect = [discovery_session, config_session]
        response = self.adapter.get_config(
            ["srl_nokia-system:system/srl_nokia-ntp:ntp", "srl_nokia-system:system/name"]
        )
        # One request per path on one session: SR Linux empties a whole reply when one selection node is unset.
        self.assertEqual(
            config_session.get_config.call_args_list,
            [
                mock.call(
                    source="running",
                    filter='<filter xmlns="urn:ietf:params:xml:ns:netconf:base:1.0" type="subtree">'
                    '<system xmlns="urn:nokia.com:srlinux:general:system"><ntp xmlns="urn:nokia.com:srlinux:linux:ntp"/>'
                    "</system></filter>",
                ),
                mock.call(
                    source="running",
                    filter='<filter xmlns="urn:ietf:params:xml:ns:netconf:base:1.0" type="subtree">'
                    '<system xmlns="urn:nokia.com:srlinux:general:system"><name/></system></filter>',
                ),
            ],
        )
        self.assertEqual((response.encoding, response.data), ("xml", b"<replies><data/><data/></replies>"))

    @mock.patch("yang_adapters.adapters.netconf.manager.connect")
    def test_fetch_schema(self, connect):
        session = connect.return_value = _netconf_session()
        session.get_schema.return_value = mock.Mock(data="module srl_nokia-ntp {}")
        self.assertEqual(self.adapter.fetch_schema("srl_nokia-ntp", "2024-01-01"), "module srl_nokia-ntp {}")
        session.get_schema.assert_called_once_with("srl_nokia-ntp", version="2024-01-01")
        session.get_schema.side_effect = RPCError(mock.MagicMock())
        self.assertIsNone(self.adapter.fetch_schema("missing", None))
