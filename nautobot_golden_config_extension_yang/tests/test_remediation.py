"""Test remediation planning and the approval-gated "Remediate YANG Drift" job."""

import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.dcim.models import Device
from nautobot.extras.choices import ApprovalWorkflowStateChoices, JobExecutionType, JobResultStatusChoices
from nautobot.extras.models import ApprovalWorkflow, ApprovalWorkflowDefinition, Job, ScheduledJob
from nautobot.users.models import ObjectPermission
from nautobot_golden_config.models import ComplianceFeature, ConfigCompliance
from yang_adapters.types import SetResult

from nautobot_golden_config_extension_yang import compiled
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.jobs import run_is_approved
from nautobot_golden_config_extension_yang.remediation import digest, plan_device
from nautobot_golden_config_extension_yang.rules import YangSetupError
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import DEVIATIONS, TYPES, factory
from nautobot_golden_config_extension_yang.tests.test_yang_rules import CATALOG, SYSTEM

ACTUAL_NTP = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.9"}]}}
INTENDED_NTP = {"lab-sys:ntp": {"enabled": True, "server": [{"address": "192.0.2.1", "prefer": True}]}}


class FakeAdapter:
    """Renders the changed paths as the payload and records pushes."""

    def __init__(self, fail=False):
        self.fail = fail
        self.pushed = []

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        pass

    def set_config(self, changes, dry_run=True):
        """Record a push; fail it when asked to."""
        if not dry_run:
            if self.fail:
                raise ConnectionError("commit rejected")
            self.pushed.append(changes)
        payload = json.dumps([[change.operation, change.path] for change in changes])
        return SetResult(dry_run=dry_run, payload=payload, committed=not dry_run, detail="Committed.")


@mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG)
class RemediationTest(TransactionTestCase):
    """Non-compliant YANG results become reviewed payloads; pushing needs an approved run and the reviewed digest."""

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.platform, devices = fixtures.create_lab_devices()
        self.device = devices[0]
        with mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG):
            SchemaDiscovery(
                adapter_factory=factory({"lab-types": TYPES, "lab-sys": SYSTEM, "lab-dev": DEVIATIONS})
            ).run(self.device)
            ntp = fixtures.yang_rule(
                ComplianceFeature.objects.create(name="ntp", slug="ntp"), self.platform, "lab-sys:system/ntp"
            )
            aaa = fixtures.yang_rule(
                ComplianceFeature.objects.create(name="aaa", slug="aaa"), self.platform, "lab-sys:system/aaa"
            )
            for rule, actual, intended in (
                (ntp, ACTUAL_NTP, INTENDED_NTP),
                (aaa, {}, {"lab-sys:aaa": {"user": [{"name": "admin", "password": "<masked>"}]}}),
            ):
                ConfigCompliance.objects.create(device=self.device, rule=rule, actual=actual, intended=intended)
        self.adapter = FakeAdapter()
        patcher = mock.patch(
            "nautobot_golden_config_extension_yang.remediation.open_adapter", return_value=self.adapter
        )
        self.open_adapter = patcher.start()
        self.addCleanup(patcher.stop)
        self.user = get_user_model().objects.create_superuser(username="remediation-user")
        self.job = Job.objects.get(job_class_name="RemediateYangDrift")
        self.job.enabled = True
        self.job.save()

    def run_job(self, **kwargs):
        """Run the job for the test device as a superuser."""
        return run_job_for_testing(
            self.job, username=self.user.username, job_kwargs={"devices": [self.device.pk], **kwargs}
        )

    def test_plan_groups_changes_and_skips_unsafe_rules(self, _catalog):
        plan = plan_device(self.device)
        self.assertEqual(plan.skipped.keys(), {"aaa"})
        self.assertIn("masked values", plan.skipped["aaa"])
        (transaction,) = plan.transactions
        self.assertEqual((transaction.protocol, transaction.features), ("gnmi", ["ntp"]))
        # A container is replaced as a whole at the rule path.
        self.assertEqual(json.loads(transaction.payload), [["replace", "lab-sys:system/ntp"]])
        self.assertEqual(self.adapter.pushed, [])

    def test_credentials_in_intended_data_are_never_planned(self, _catalog):
        ConfigCompliance.objects.filter(rule__feature__name="aaa").update(
            intended={"lab-sys:aaa": {"user": [{"name": "admin", "password": "clear-text-value"}]}}
        )
        plan = plan_device(self.device)
        self.assertIn("holds credentials", plan.skipped["aaa"])
        self.assertNotIn("clear-text-value", plan.payloads)

    def test_device_setup_errors_skip_its_rules(self, _catalog):
        self.open_adapter.side_effect = YangSetupError(f"{self.device} has no primary IP address.")
        plan = plan_device(self.device)
        self.assertEqual(plan.transactions, [])
        self.assertIn("no primary IP address", plan.skipped["ntp"])

    def test_devices_the_user_cannot_change_are_not_remediated(self, _catalog):
        viewer = get_user_model().objects.create_user(username="remediation-viewer")
        permission = ObjectPermission.objects.create(name="View devices", actions=["view"])
        permission.object_types.add(ContentType.objects.get_for_model(Device))
        permission.users.add(viewer)
        result = run_job_for_testing(
            self.job, username=viewer.username, job_kwargs={"devices": [self.device.pk], "dryrun": True}
        )
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertTrue(result.job_log_entries.filter(message__contains="permission to change this device").exists())
        self.assertFalse(result.files.filter(name="remediation_payloads.txt").exists())

    def test_dry_run_shows_payloads_and_digest(self, _catalog):
        result = self.run_job(dryrun=True)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        fingerprint = digest([plan_device(self.device)])
        self.assertTrue(result.job_log_entries.filter(message__contains=fingerprint).exists())
        self.assertIn("lab-sys:system/ntp", result.files.get(name="remediation_payloads.txt").file.read().decode())
        self.assertEqual(self.adapter.pushed, [])

    def test_push_needs_approval_and_the_reviewed_digest(self, _catalog):
        fingerprint = digest([plan_device(self.device)])
        cases = (
            (False, fingerprint, "needs an approved run"),
            (True, "0000000000000000", "payloads changed since the dry run"),
        )
        for approved, given, message in cases:
            with (
                self.subTest(approved=approved),
                mock.patch("nautobot_golden_config_extension_yang.jobs.run_is_approved", return_value=approved),
            ):
                result = self.run_job(dryrun=False, payload_digest=given)
                self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
                self.assertTrue(result.job_log_entries.filter(message__contains=message).exists())
        self.assertEqual(self.adapter.pushed, [])

        with mock.patch("nautobot_golden_config_extension_yang.jobs.run_is_approved", return_value=True):
            result = self.run_job(dryrun=False, payload_digest=fingerprint)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(
            [[change.path for change in changes] for changes in self.adapter.pushed], [["lab-sys:system/ntp"]]
        )

    def test_failed_push_fails_the_job(self, _catalog):
        self.adapter.fail = True
        with mock.patch("nautobot_golden_config_extension_yang.jobs.run_is_approved", return_value=True):
            result = self.run_job(dryrun=False, payload_digest=digest([plan_device(self.device)]))
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertTrue(result.job_log_entries.filter(message__contains="commit rejected").exists())

    def test_run_is_approved(self, _catalog):
        scheduled = ScheduledJob.create_schedule(
            self.job,
            self.user,
            interval=JobExecutionType.TYPE_IMMEDIATELY,
            start_time=timezone.now(),
            job_kwargs={"devices": [str(self.device.pk)]},
        )
        self.assertFalse(run_is_approved(SimpleNamespace(scheduled_job=None)))
        self.assertFalse(run_is_approved(SimpleNamespace(scheduled_job=scheduled)))
        scheduled_job_type = ContentType.objects.get_for_model(ScheduledJob)
        definition = ApprovalWorkflowDefinition.objects.create(
            name="YANG Remediation",
            model_content_type=scheduled_job_type,
            model_constraints={"job_model__job_class_name": "RemediateYangDrift"},
        )
        for state, approved in (
            (ApprovalWorkflowStateChoices.PENDING, False),
            (ApprovalWorkflowStateChoices.APPROVED, True),
        ):
            ApprovalWorkflow.objects.update_or_create(
                approval_workflow_definition=definition,
                object_under_review_content_type=scheduled_job_type,
                object_under_review_object_id=scheduled.pk,
                defaults={"current_state": state, "user": self.user},
            )
            self.assertEqual(run_is_approved(SimpleNamespace(scheduled_job=scheduled)), approved)
