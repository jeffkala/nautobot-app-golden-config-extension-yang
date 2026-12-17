"""Test remediation payloads and the adapters' transactional `set_config`."""

import json
import unittest
from unittest import mock

from lxml import etree
from yang_adapters import paths, remediation, schema
from yang_adapters.adapters.gnmi import GnmiAdapter
from yang_adapters.adapters.netconf import NetconfAdapter
from yang_adapters.constants import NETCONF_BASE_NS
from yang_adapters.types import Change

from tests.test_normalize import LOG, SYS

NTP = "lab-sys:system/ntp"
SERVERS = "lab-sys:system/ntp/server"
NC_OPERATION = f"{{{NETCONF_BASE_NS}}}operation"


class RemediationTestCase(unittest.TestCase):
    def setUp(self):
        self.compiled = schema.compile_modules({"lab-sys": SYS, "lab-log": LOG}, {"lab-sys": [], "lab-log": []})
        self.addCleanup(self.compiled.close)


class ChangesForTest(RemediationTestCase):
    """Intended and actual documents become the smallest set of whole-node changes."""

    def test_containers_and_leaves_are_replaced_or_deleted(self):
        intended = {"lab-sys:ntp": {"enabled": True}}
        cases = (
            (intended, {"lab-sys:ntp": {"enabled": False}}, [Change("replace", NTP, intended)]),
            (intended, intended, []),
            ({}, {"lab-sys:ntp": {"enabled": True}}, [Change("delete", NTP)]),
        )
        for wanted, actual, expected in cases:
            with self.subTest(wanted=wanted, actual=actual):
                self.assertEqual(remediation.changes_for(self.compiled, NTP, wanted, actual), expected)

    def test_list_entries_are_replaced_and_extra_entries_deleted(self):
        intended = {"lab-sys:server": [{"address": "192.0.2.1", "prefer": True}, {"address": "192.0.2.2"}]}
        actual = {"lab-sys:server": [{"address": "192.0.2.2"}, {"address": "192.0.2.9"}]}
        self.assertEqual(
            remediation.changes_for(self.compiled, SERVERS, intended, actual),
            [
                Change(
                    "replace",
                    f"{SERVERS}[address=192.0.2.1]",
                    {"lab-sys:server": [{"address": "192.0.2.1", "prefer": True}]},
                ),
                Change("delete", f"{SERVERS}[address=192.0.2.9]"),
            ],
        )

    def test_masked_secrets_are_never_pushed(self):
        with self.assertRaisesRegex(remediation.RemediationError, "masked secrets"):
            remediation.changes_for(self.compiled, NTP, {"lab-sys:ntp": {"key": "<masked>"}}, {})


class PayloadTest(RemediationTestCase):
    """Changes render as one gNMI SetRequest, or one NETCONF `<config>` per change."""

    CHANGES = [
        Change("replace", NTP, {"lab-sys:ntp": {"enabled": True}}),
        Change("replace", f"{SERVERS}[address=192.0.2.1]", {"lab-sys:server": [{"address": "192.0.2.1"}]}),
        Change("delete", f"{SERVERS}[address=192.0.2.9]"),
    ]

    def test_gnmi_set(self):
        self.assertEqual(
            remediation.gnmi_set(self.CHANGES),
            {
                "delete": [paths.to_gnmi(f"{SERVERS}[address=192.0.2.9]")],
                "replace": [
                    (paths.to_gnmi(NTP), {"enabled": True}),
                    # A keyed path addresses one entry, so its value is the entry, not a list.
                    (paths.to_gnmi(f"{SERVERS}[address=192.0.2.1]"), {"address": "192.0.2.1"}),
                ],
                "update": [],
            },
        )

    def test_netconf_configs(self):
        configs = [etree.fromstring(config) for config in remediation.netconf_configs(self.compiled, self.CHANGES)]
        operations = [
            [(etree.QName(node).localname, node.get(NC_OPERATION)) for node in config.iter() if node.get(NC_OPERATION)]
            for config in configs
        ]
        self.assertEqual(operations, [[("ntp", "replace")], [("server", "replace")], [("server", "remove")]])
        removed = configs[2].find(".//{urn:lab:sys}server")
        self.assertEqual(removed.findtext("{urn:lab:sys}address"), "192.0.2.9")
        self.assertEqual(configs[0].find("{urn:lab:sys}system/{urn:lab:sys}ntp/{urn:lab:sys}enabled").text, "true")


class GnmiSetConfigTest(unittest.TestCase):
    """gNMI pushes one SetRequest with JSON-encoded values; a dry run never connects."""

    CHANGES = [Change("replace", "lab-sys:system/hostname", {"lab-sys:hostname": "leaf1"})]

    @mock.patch("yang_adapters.adapters.gnmi.gNMIclient")
    def test_dry_run_and_push(self, client_class):
        adapter = GnmiAdapter("192.0.2.1", "user", "pass")
        dry = adapter.set_config(self.CHANGES)
        self.assertTrue(dry.dry_run)
        self.assertEqual(json.loads(dry.payload), {"replace": [[paths.to_gnmi("lab-sys:system/hostname"), "leaf1"]]})
        client_class.assert_not_called()

        client = client_class.return_value.__enter__.return_value
        client.set.return_value = {"timestamp": 7}
        result = adapter.set_config(self.CHANGES, dry_run=False)
        self.assertTrue(result.committed)
        client.set.assert_called_once_with(
            delete=None,
            replace=[(paths.to_gnmi("lab-sys:system/hostname"), '"leaf1"')],
            update=None,
            encoding="json_ietf",
        )


class NetconfSetConfigTest(RemediationTestCase):
    """NETCONF commits through the locked candidate with a confirmed commit, and leaves running alone on error."""

    CHANGES = [Change("replace", NTP, {"lab-sys:ntp": {"enabled": True}})]

    def push(self, session):
        adapter = NetconfAdapter("192.0.2.1", "user", "pass", schema=self.compiled, confirm_timeout=60)
        with (
            mock.patch("yang_adapters.adapters.netconf.manager.connect") as connect,
            mock.patch.object(adapter, "get_config") as read_back,
        ):
            connect.return_value.__enter__.return_value = session
            return adapter.set_config(self.CHANGES, dry_run=False), read_back

    def test_confirmed_commit_sequence(self):
        session = mock.MagicMock()
        result, read_back = self.push(session)
        self.assertTrue(result.committed)
        session.locked.assert_called_once_with("candidate")
        self.assertEqual(
            [call[0] for call in session.method_calls if call[0] != "locked"],
            ["discard_changes", "edit_config", "validate", "commit", "commit"],
        )
        self.assertEqual(session.commit.call_args_list[0], mock.call(confirmed=True, timeout="60"))
        read_back.assert_called_once_with(["lab-sys:system"])

    def test_failure_leaves_running_unchanged(self):
        for failing, cancelled in (("validate", False), ("get_config", True)):
            with self.subTest(failing=failing):
                session = mock.MagicMock()
                adapter = NetconfAdapter("192.0.2.1", "user", "pass", schema=self.compiled)
                with (
                    mock.patch("yang_adapters.adapters.netconf.manager.connect") as connect,
                    mock.patch.object(adapter, "get_config"),
                ):
                    connect.return_value.__enter__.return_value = session
                    target = adapter.get_config if failing == "get_config" else getattr(session, failing)
                    target.side_effect = RuntimeError("boom")
                    with self.assertRaisesRegex(RuntimeError, "boom"):
                        adapter.set_config(self.CHANGES, dry_run=False)
                self.assertEqual(session.cancel_commit.called, cancelled)
                self.assertEqual(session.discard_changes.call_count, 2)

    def test_push_needs_the_schema(self):
        with self.assertRaisesRegex(remediation.RemediationError, "compiled schema"):
            NetconfAdapter("192.0.2.1", "user", "pass").set_config(self.CHANGES)
