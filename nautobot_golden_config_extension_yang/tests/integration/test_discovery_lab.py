"""Run the discovery job against the SR Linux lab (read-only toward the devices)."""

import unittest

from django.contrib.auth import get_user_model
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.tests.integration.lab import (
    CURRENT,
    LAB_ENABLED,
    PREVIOUS,
    SKIP_REASON,
    create_lab,
)

NTP_KEYS = "openconfig-system:system/ntp/ntp-keys"


@unittest.skipUnless(LAB_ENABLED, SKIP_REASON)
class DiscoverSchemasLabTest(TransactionTestCase):
    """Discover both lab releases over NETCONF and gNMI through the job."""

    def setUp(self):
        super().setUp()
        self.platform, self.versions, _devices = create_lab()
        get_user_model().objects.create_superuser(username="test-user")
        self.job = Job.objects.get(job_class_name="DiscoverSchemas")
        self.job.enabled = True
        self.job.save()

    def run_discovery(self):
        """Run the discovery job for both releases."""
        result = run_job_for_testing(
            self.job, job_kwargs={"software_versions": [v.pk for v in self.versions.values()], "force": False}
        )
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        return result

    def binding(self, version, protocol):
        """The binding of `version` for `protocol`."""
        return models.SchemaBinding.objects.get(software_version=self.versions[version], protocol=protocol)

    def test_discovers_both_releases_over_both_protocols(self):
        self.run_discovery()
        for version in (PREVIOUS, CURRENT):
            for protocol in (choices.ProtocolChoices.NETCONF, choices.ProtocolChoices.GNMI):
                with self.subTest(version=version, protocol=protocol):
                    schema_set = self.binding(version, protocol).schema_set
                    self.assertEqual(schema_set.compile_status, choices.CompileStatusChoices.OK, schema_set.compile_log)
                    paths = set(schema_set.tracked_paths.values_list("canonical_path", flat=True))
                    # Nokia's deviations mark OpenConfig NTP keys not supported on the previous release.
                    self.assertEqual(NTP_KEYS in paths, version == CURRENT)
                    self.assertGreaterEqual(len(paths), 13)
        self.assertEqual(self.platform.yang_setting.default_protocol, choices.ProtocolChoices.GNMI)

        # Same-revision source changes between the releases are flagged (MH-7).
        self.assertIn(
            "openconfig-mpls@2024-06-19: same revision as a stored module, different source",
            self.binding(CURRENT, choices.ProtocolChoices.NETCONF).schema_set.compile_log,
        )

        # Probes read each tracked path: the lab sets a login banner and buffered logging, but no NTP keys.
        verify = Job.objects.get(job_class_name="VerifyTrackedPaths")
        verify.enabled = True
        verify.save()
        result = run_job_for_testing(verify, job_kwargs={"software_versions": [self.versions[CURRENT].pk]})
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        for protocol in (choices.ProtocolChoices.NETCONF, choices.ProtocolChoices.GNMI):
            with self.subTest(probe=protocol):
                statuses = dict(
                    self.binding(CURRENT, protocol).schema_set.tracked_paths.values_list("canonical_path", "status")
                )
                self.assertEqual(statuses["openconfig-system:system/config/login-banner"], "verified")
                self.assertEqual(statuses["srl_nokia-system:system/srl_nokia-logging:logging/buffer"], "verified")
                self.assertEqual(statuses[NTP_KEYS], "empty")
                self.assertNotIn("error", statuses.values())

        # A second run finds both releases unchanged and creates nothing.
        schema_sets = set(models.SchemaSet.objects.values_list("pk", flat=True))
        self.run_discovery()
        self.assertEqual(set(models.SchemaSet.objects.values_list("pk", flat=True)), schema_sets)
