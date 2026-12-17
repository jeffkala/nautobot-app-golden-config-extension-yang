"""Test the Discover YANG Schemas job."""

from functools import partial
from unittest import mock

from django.contrib.auth import get_user_model
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.tests import fixtures


class DiscoverSchemasJobTest(TransactionTestCase):
    """The job discovers one device per selected software version."""

    def setUp(self):
        super().setUp()
        self.platform, self.devices = fixtures.create_lab_devices()
        fixtures.lab_rule(self.platform, "ntp", fixtures.NTP)
        self.job = Job.objects.get(job_class_name="DiscoverSchemas")
        self.job.enabled = True
        self.job.save()
        patcher = mock.patch(
            "nautobot_golden_config_extension_yang.jobs.SchemaDiscovery",
            side_effect=partial(SchemaDiscovery, adapter_factory=fixtures.adapter_factory()),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_job(self, **kwargs):
        """Run the job as a superuser."""
        get_user_model().objects.create_superuser(username="discovery-user")
        return run_job_for_testing(self.job, username="discovery-user", job_kwargs=kwargs)

    def test_one_schema_per_selected_software_version(self):
        result = self.run_job(software_versions=[self.devices[1].software_version.pk], devices=[self.devices[0].pk])
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(
            sorted(models.YangSchema.objects.values_list("software_version__version", "discovered_from__name")),
            [("1.0", "lab0"), ("2.0", "lab1")],
        )

    def test_nothing_selected_fails(self):
        result = self.run_job()
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertFalse(models.YangSchema.objects.exists())
