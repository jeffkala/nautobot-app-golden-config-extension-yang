"""Test the discovery jobs and the software version Job Button the app creates."""

from functools import partial
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.dcim.models import SoftwareVersion
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job, JobButton

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.signals import DISCOVERY_BUTTON_NAME, create_discovery_button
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
        self.discovery_class = patcher.start()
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

    def test_options_are_passed_to_discovery(self):
        result = self.run_job(devices=[self.devices[0].pk], force=True, per_device_type=True)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        _, kwargs = self.discovery_class.call_args
        self.assertEqual((kwargs["force"], kwargs["per_device_type"]), (True, True))
        self.assertEqual(models.YangSchema.objects.get().device_type, self.devices[0].device_type)

    def test_no_reachable_device_fails(self):
        self.devices[0].primary_ip4 = None
        self.devices[0].validated_save()
        result = self.run_job(devices=[self.devices[0].pk])
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertFalse(models.YangSchema.objects.exists())

    def test_discovery_failure_fails_the_job(self):
        self.discovery_class.side_effect = partial(
            SchemaDiscovery, adapter_factory=fixtures.adapter_factory(failing=("gnmi", "netconf", "restconf"))
        )
        result = self.run_job(devices=[self.devices[0].pk])
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertFalse(models.YangSchema.objects.exists())


class DiscoverThisVersionTest(TransactionTestCase):
    """The Job Button on a software version discovers that version from one of its devices."""

    def setUp(self):
        super().setUp()
        self.platform, self.devices = fixtures.create_lab_devices()
        self.job = Job.objects.get(job_class_name="DiscoverThisVersion")
        self.job.enabled = True
        self.job.save()
        JobButton.objects.filter(job=self.job).delete()
        create_discovery_button(sender=None)
        patcher = mock.patch(
            "nautobot_golden_config_extension_yang.jobs.SchemaDiscovery",
            side_effect=partial(SchemaDiscovery, adapter_factory=fixtures.adapter_factory()),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        get_user_model().objects.create_superuser(username="button-user")

    def press(self, obj, model_name="dcim.softwareversion"):
        """Run the receiver as the button does."""
        return run_job_for_testing(
            self.job, username="button-user", job_kwargs={"object_pk": str(obj.pk), "object_model_name": model_name}
        )

    def test_button_discovers_the_version(self):
        version = self.devices[1].software_version
        result = self.press(version)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.assertEqual(models.YangSchema.objects.get().software_version, version)

    def test_version_without_a_usable_device_fails(self):
        version = SoftwareVersion.objects.create(
            version="9.9", platform=self.platform, status=fixtures.active_status(SoftwareVersion)
        )
        result = self.press(version)
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_FAILURE)
        self.assertFalse(models.YangSchema.objects.exists())


class DiscoveryButtonTest(TransactionTestCase):
    """The app creates its Job Button once, and leaves buttons an administrator changed alone."""

    def setUp(self):
        super().setUp()
        self.job = Job.objects.get(job_class_name="DiscoverThisVersion")
        JobButton.objects.filter(job=self.job).delete()

    def test_button_is_created_once_for_software_versions(self):
        create_discovery_button(sender=None)
        create_discovery_button(sender=None)
        button = JobButton.objects.get(job=self.job)
        self.assertEqual(button.name, DISCOVERY_BUTTON_NAME)
        self.assertEqual(list(button.content_types.all()), [ContentType.objects.get_for_model(SoftwareVersion)])
        # The job starts disabled, and Nautobot refuses an enabled button for it.
        self.assertFalse(button.enabled)

    def test_button_follows_an_enabled_job(self):
        self.job.enabled = True
        self.job.save()
        create_discovery_button(sender=None)
        self.assertTrue(JobButton.objects.get(job=self.job).enabled)

    def test_changed_button_and_taken_name_are_left_alone(self):
        create_discovery_button(sender=None)
        JobButton.objects.filter(job=self.job).update(name="Renamed", enabled=False)
        create_discovery_button(sender=None)
        self.assertEqual(list(JobButton.objects.filter(job=self.job).values_list("name", flat=True)), ["Renamed"])

        JobButton.objects.filter(job=self.job).delete()
        other = Job.objects.get(job_class_name="DiscoverSchemas")
        JobButton.objects.create(name=DISCOVERY_BUTTON_NAME, job=other, text="Other", enabled=False)
        create_discovery_button(sender=None)
        self.assertFalse(JobButton.objects.filter(job=self.job).exists())
