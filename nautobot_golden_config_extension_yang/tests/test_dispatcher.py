"""Test the dispatcher Golden Config's backup, intended and deploy jobs call for YANG platforms."""

import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from nautobot.apps.testing import TestCase
from nornir.core.task import Result
from nornir_nautobot.exceptions import NornirNautobotException
from nornir_nautobot.plugins.tasks.dispatcher.default import NetmikoDefault

from nautobot_golden_config_extension_yang import compiled
from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.dispatcher import NokiaSrlYang, intended_document
from nautobot_golden_config_extension_yang.remediation import push
from nautobot_golden_config_extension_yang.tests import fixtures

TASK = SimpleNamespace(host=None)


class IntendedDocumentTest(TestCase):
    """The rendered intended template is YAML or JSON keyed by rule path."""

    def test_yaml_and_json_become_the_same_document(self):
        yaml_text = f'"{fixtures.HOSTNAME}":\n  lab-sys:hostname: lab0\n"{fixtures.BANNER}":\n'
        json_text = json.dumps({fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"}, fixtures.BANNER: None})
        expected = {fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"}, fixtures.BANNER: {}}
        self.assertEqual(intended_document(yaml_text), expected)
        self.assertEqual(intended_document(json_text), expected)
        self.assertEqual(intended_document(""), {})

    def test_text_that_is_not_a_mapping_of_documents_is_rejected(self):
        for text, message in (
            ("- a\n- b\n", "must be a mapping of rule paths"),
            (f'"{fixtures.HOSTNAME}": lab0\n', f"The value for `{fixtures.HOSTNAME}` must be a mapping"),
            ("key: [unclosed\n", "not YAML or JSON"),
        ):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, message):
                    intended_document(text)


class DispatcherTest(TestCase):
    """Backup, intended and merge on lab devices; release 1.0 lacks `login-banner`."""

    @classmethod
    def setUpTestData(cls):
        cls.platform, cls.devices, cls.rules = fixtures.create_lab()

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.logger = mock.Mock()
        folder = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def backup(self, device, failing=("restconf",)):
        """Run the dispatcher's `get_config` against lab adapters."""
        factory = fixtures.adapter_factory(failing=failing)
        with mock.patch(
            "nautobot_golden_config_extension_yang.dispatcher.collect_documents",
            side_effect=lambda obj: collect_documents(obj, adapter_factory=factory),
        ):
            return NokiaSrlYang.get_config(TASK, self.logger, device, str(self.folder / "backup.json"), [], [])

    def test_backup_writes_the_json_document_and_warns_for_paths_the_release_lacks(self):
        result = self.backup(self.devices[0])
        document = json.loads(result.result["config"])
        self.assertEqual(json.loads((self.folder / "backup.json").read_text()), document)
        self.assertEqual(document[fixtures.HOSTNAME], {"lab-sys:hostname": "lab0"})
        self.assertNotIn(fixtures.BANNER, document)
        (message,), kwargs = self.logger.warning.call_args
        self.assertIn(f"does not have `{fixtures.BANNER}`", message)
        self.assertEqual(kwargs, {"extra": {"object": self.devices[0]}})

    def test_backup_failure_is_reported_to_golden_config(self):
        with self.assertRaisesRegex(NornirNautobotException, "YANG backup failed: connection refused"):
            self.backup(self.devices[0], failing=("gnmi",))
        self.assertFalse((self.folder / "backup.json").exists())

    def test_intended_configuration_is_stored_as_json(self):
        output = self.folder / "intended.json"
        rendered = Result(host=None, result={"config": f'"{fixtures.HOSTNAME}":\n  lab-sys:hostname: lab0\n'})
        with mock.patch.object(NetmikoDefault, "generate_config", return_value=rendered):
            result = NokiaSrlYang.generate_config(TASK, self.logger, self.devices[0], "t.j2", "/", str(output))
        self.assertEqual(json.loads(output.read_text()), {fixtures.HOSTNAME: {"lab-sys:hostname": "lab0"}})
        self.assertEqual(result.result["config"], output.read_text())
        rendered.result["config"] = "- not a mapping\n"
        with mock.patch.object(NetmikoDefault, "generate_config", return_value=rendered):
            with self.assertRaisesRegex(NornirNautobotException, "is not usable"):
                NokiaSrlYang.generate_config(TASK, self.logger, self.devices[0], "t.j2", "/", str(output))

    def test_merge_pushes_the_plan_changes(self):
        adapter = fixtures.LabAdapter("gnmi", {})
        plan = "# Not remediated: reason\n" + json.dumps(
            {"operation": "update", "path": fixtures.HOSTNAME, "data": {"lab-sys:hostname": "lab9"}}
        )
        with mock.patch(
            "nautobot_golden_config_extension_yang.dispatcher.push",
            side_effect=lambda device, changes: push(device, changes, adapter_factory=lambda *a, **k: adapter),
        ):
            result = NokiaSrlYang.merge_config(TASK, self.logger, self.devices[0], plan)
            self.assertTrue(result.changed)
            self.assertEqual([change.path for change in adapter.pushed[0]], [fixtures.HOSTNAME])
            empty = NokiaSrlYang.merge_config(TASK, self.logger, self.devices[0], "# Not remediated: reason\n")
            self.assertFalse(empty.changed)
            with self.assertRaisesRegex(NornirNautobotException, "YANG config merge failed: Line 1"):
                NokiaSrlYang.merge_config(TASK, self.logger, self.devices[0], "set / system")
        self.assertEqual(len(adapter.pushed), 1)
