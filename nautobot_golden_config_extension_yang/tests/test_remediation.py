"""Test remediation plan text for YANG rules, and pushing approved plans."""

import json
from types import SimpleNamespace

from nautobot.apps.testing import TestCase
from yang_adapters.types import Change

from nautobot_golden_config_extension_yang import compiled
from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.remediation import PlanError, get_custom_remediation, parse_plan, push
from nautobot_golden_config_extension_yang.tests import fixtures

INTENDED_NTP = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.1", "prefer": True}]}}


@fixtures.yang_platform
class RemediationPlanTest(TestCase):
    """Non-compliant YANG results become one JSON change per line; what cannot be remediated is a `#` line."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.device = self.devices[1]
        self.actual, _ = collect_documents(self.device, adapter_factory=fixtures.adapter_factory())

    def plan(self, slug, intended, device=None):
        """The plan text for the rule `slug` against the backup."""
        return get_custom_remediation(
            SimpleNamespace(rule=self.rules[slug], device=device or self.device, actual=self.actual, intended=intended)
        )

    def test_plan_lines_are_changes_the_deploy_job_reads_back(self):
        text = self.plan("ntp", {fixtures.NTP: INTENDED_NTP})
        changes = parse_plan(text)
        # A container is replaced as a whole at the rule path.
        self.assertEqual([(change.operation, change.path) for change in changes], [("replace", fixtures.NTP)])
        self.assertEqual(json.loads(text.splitlines()[0])["data"], INTENDED_NTP)

    def test_what_cannot_be_remediated_is_a_comment(self):
        cases = (
            (
                "aaa",
                {fixtures.AAA: {"lab-sys:aaa": {"user": [{"name": "admin", "password": "clear"}]}}},
                "holds credentials",
            ),
            ("ntp", {fixtures.NTP: {"lab-sys:ntp": {"servers": []}}}, "is not valid"),
        )
        for slug, intended, reason in cases:
            with self.subTest(slug=slug):
                text = self.plan(slug, intended)
                self.assertTrue(text.startswith("# Not remediated:"), text)
                self.assertIn(reason, text)
                self.assertNotIn('"clear"', text)
                self.assertEqual(parse_plan(text), [])
        text = self.plan("system", {fixtures.HOSTNAME: {"lab-sys:hostname": "lab9"}}, device=self.devices[0])
        self.assertIn(f"`{fixtures.BANNER}` is not in the YANG schema of", text)

    def test_other_rules_have_no_plan(self):
        rule = self.rules["ntp"]
        rule.platform.network_driver = "cisco_ios"
        self.assertEqual(
            get_custom_remediation(SimpleNamespace(rule=rule, device=self.device, actual={}, intended={})), ""
        )


class ParsePlanTest(TestCase):
    """Plan text is checked line by line before anything is pushed."""

    def test_comments_and_blank_lines_are_skipped(self):
        text = '# Not remediated: reason\n\n{"operation": "delete", "path": "lab-sys:system/ntp"}\n'
        self.assertEqual(parse_plan(text), [Change(operation="delete", path="lab-sys:system/ntp", data=None)])

    def test_lines_that_are_not_changes_are_rejected(self):
        for line in (
            "set / system ntp",
            '{"operation": "merge", "path": "lab-sys:system/ntp"}',
            '{"operation": "update", "path": "lab-sys:system/ntp"}',
            "[1, 2]",
        ):
            with self.subTest(line=line):
                with self.assertRaisesRegex(PlanError, "Line 2 of the config plan is not a change"):
                    parse_plan(f"# header\n{line}")


class PushTest(TestCase):
    """Changes are validated against the device's schema, then pushed as one transaction."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.adapter = fixtures.LabAdapter("gnmi", {})
        self.calls = []

    def factory(self, device, protocol, **kwargs):
        """Record how the adapter was opened."""
        self.calls.append((device, protocol, sorted(kwargs)))
        return self.adapter

    def test_valid_changes_are_pushed(self):
        changes = [Change("replace", fixtures.NTP, INTENDED_NTP), Change("delete", fixtures.ACL)]
        results = push(self.devices[0], changes, adapter_factory=self.factory)
        self.assertEqual(self.adapter.pushed, [changes])
        self.assertTrue(results[0].committed)
        self.assertEqual(self.calls, [(self.devices[0], "gnmi", ["compiled"])])

    def test_invalid_changes_are_refused_before_connecting(self):
        cases = (
            (Change("delete", fixtures.BANNER), "is not in the compiled schema"),
            (Change("replace", fixtures.NTP, {"lab-sys:ntp": {"servers": []}}), fixtures.NTP),
            (
                Change("replace", fixtures.AAA, {"lab-sys:aaa": {"user": [{"name": "a", "password": "<masked>"}]}}),
                "holds credentials",
            ),
        )
        for change, message in cases:
            with self.subTest(path=change.path):
                with self.assertRaisesRegex(PlanError, message):
                    push(self.devices[0], [change], adapter_factory=self.factory)
        self.assertEqual(self.calls, [])
