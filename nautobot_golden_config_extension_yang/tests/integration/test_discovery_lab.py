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
    create_pack,
)

NTP_KEYS = "openconfig-system:system/ntp/ntp-keys"


@unittest.skipUnless(LAB_ENABLED, SKIP_REASON)
class DiscoverSchemasLabTest(TransactionTestCase):
    """Discover both lab releases through the job, with the pack's rules read on the devices."""

    def setUp(self):
        super().setUp()
        self.platform, self.versions, _devices = create_lab()
        create_pack(self.platform)
        get_user_model().objects.create_superuser(username="test-user")
        self.job = Job.objects.get(job_class_name="DiscoverSchemas")
        self.job.enabled = True
        self.job.save()

    def run_discovery(self, force=False):
        """Run the discovery job for both releases."""
        result = run_job_for_testing(
            self.job, job_kwargs={"software_versions": [v.pk for v in self.versions.values()], "force": force}
        )
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        return result

    def test_discovers_both_releases(self):
        # Force fetches every source, so the second release's same-revision changes are found (MH-7).
        self.run_discovery(force=True)
        for version in (PREVIOUS, CURRENT):
            with self.subTest(version=version):
                yang_schema = models.YangSchema.objects.get(software_version=self.versions[version])
                self.assertEqual(yang_schema.compile_status, choices.CompileStatusChoices.OK, yang_schema.compile_log)
                # SR Linux has no RESTCONF server, so gNMI is chosen.
                self.assertEqual(yang_schema.protocol, choices.ProtocolChoices.GNMI)
                self.assertEqual(set(yang_schema.protocols), {"gnmi", "netconf"})
                statuses = {path: entry["status"] for path, entry in yang_schema.path_status.items()}
                # The lab sets a login banner and buffered logging; Nokia's deviations remove OpenConfig NTP keys
                # from the previous release, and the current one has none configured.
                self.assertEqual(statuses["openconfig-system:system/config/login-banner"], "verified")
                self.assertEqual(statuses["srl_nokia-system:system/srl_nokia-logging:logging/buffer"], "verified")
                self.assertEqual(statuses[NTP_KEYS], "not_in_schema" if version == PREVIOUS else "empty")
                self.assertNotIn("error", statuses.values())
                # The whole release is stored: every config path, with the module that defines it.
                self.assertGreater(yang_schema.paths.count(), 4000)
                timeout = yang_schema.paths.get(path="srl_nokia-system:system/srl_nokia-ssh:ssh-server/timeout")
                self.assertEqual(timeout.module, "srl_nokia-ssh")
                self.assertIn("idle timeout", timeout.description)

        # Same-revision source changes between the releases are flagged (MH-7).
        logs = "\n".join(models.YangSchema.objects.values_list("compile_log", flat=True))
        self.assertIn(
            "`openconfig-mpls` (2024-06-19) has the same revision as a stored module but a different source.", logs
        )

        # A second run finds both releases unchanged and stores nothing new.
        schemas = dict(models.YangSchema.objects.values_list("pk", "fingerprint"))
        modules = models.YangModule.objects.count()
        self.run_discovery()
        self.assertEqual(dict(models.YangSchema.objects.values_list("pk", "fingerprint")), schemas)
        self.assertEqual(models.YangModule.objects.count(), modules)
