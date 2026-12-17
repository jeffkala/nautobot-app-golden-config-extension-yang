"""Test validation of Golden Config intended YANG documents, and the job around it."""

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from nautobot.apps.testing import TestCase, TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job
from nautobot_golden_config.models import ComplianceFeature
from yang_adapters.schema import compile_modules

from nautobot_golden_config_extension_yang import compiled
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.preflight import check_documents
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import (
    CATALOG,
    DEVIATIONS,
    SYSTEM_V1,
    SYSTEM_V2,
    TYPES,
    factory,
)

BANNER_PATH = "/restconf/data/lab-sys:system/login-banner"
HOSTNAME_PATH = "/restconf/data/lab-sys:system/hostname"


def _rule(path, feature="banner"):
    return SimpleNamespace(match_config=path, feature=feature)


class CheckDocumentsTest(TestCase):
    """Each document is validated at its rule path with readable messages; missing ones are reported."""

    def test_documents_are_checked_per_rule(self):
        documents = {
            HOSTNAME_PATH: (_rule(HOSTNAME_PATH, "hostname"), {"lab-sys:hostname": "x" * 65}),
            BANNER_PATH: (_rule(BANNER_PATH), {"lab-sys:login-banner": "Authorized only"}),
            "/restconf/data/lab-sys:system/ntp": (_rule("/restconf/data/lab-sys:system/ntp", "ntp"), None),
        }
        sources = {"lab-types": TYPES, "lab-sys": SYSTEM_V1}
        with (
            mock.patch("nautobot_golden_config_extension_yang.preflight.yang_rule") as settings,
            compile_modules(sources, dict.fromkeys(sources, ())) as schema,
        ):
            settings.return_value.canonical_path = None
            checks = {check.rule_path: check for check in check_documents(schema, documents, "netconf")}
        self.assertEqual(
            checks[HOSTNAME_PATH].errors,
            ['leaf `hostname` under `/system`: the length of "' + "x" * 65 + '" is not allowed.'],
        )
        # 1.0 has no login-banner leaf, so the rule path is not in the schema.
        self.assertIn("is not in the schema set", checks[BANNER_PATH].errors[0])
        self.assertTrue(checks["/restconf/data/lab-sys:system/ntp"].missing)


@mock.patch("nautobot_golden_config_extension_yang.rules.catalog_paths", return_value=CATALOG)
class PreflightJobTest(TransactionTestCase):
    """The job validates against each device's release, or a target release, and fails on invalid documents."""

    def setUp(self):
        super().setUp()
        compiled.clear()
        self.addCleanup(compiled.clear)
        self.platform, self.devices = fixtures.create_lab_devices()
        self.user = get_user_model().objects.create_superuser(username="preflight-user")
        self.job = Job.objects.get(job_class_name="PreflightIntended")
        self.job.enabled = True
        self.job.save()

    def test_validates_against_own_or_target_release(self, _catalog):
        for device, system in ((self.devices[0], SYSTEM_V1), (self.devices[1], SYSTEM_V2)):
            sources = {"lab-types": TYPES, "lab-sys": system, "lab-dev": DEVIATIONS}
            SchemaDiscovery(adapter_factory=factory(sources)).run(device)
        rule = fixtures.yang_rule(
            ComplianceFeature.objects.create(name="banner", slug="banner"), self.platform, "lab-sys:system/login-banner"
        )
        documents = {BANNER_PATH: (rule, {"lab-sys:login-banner": "Authorized only"})}
        settings = SimpleNamespace(intended_repository=object())
        # Device lab1 runs 2.0, which has the login-banner leaf; 1.0 does not.
        for target, status in (
            (None, JobResultStatusChoices.STATUS_SUCCESS),
            (self.devices[0].software_version, JobResultStatusChoices.STATUS_FAILURE),
        ):
            with (
                self.subTest(target=target),
                mock.patch("nautobot_golden_config_extension_yang.jobs.intended_documents", return_value=documents),
                mock.patch(
                    "nautobot_golden_config_extension_yang.jobs.GoldenConfigSetting.objects.get_for_device",
                    return_value=settings,
                ),
            ):
                result = run_job_for_testing(
                    self.job,
                    username=self.user.username,
                    job_kwargs={
                        "devices": [self.devices[1].pk],
                        "target_software_version": target.pk if target else None,
                    },
                )
                self.assertEqual(result.status, status, result.traceback)
                self.assertEqual(
                    result.job_log_entries.filter(message__contains="not in the schema set").exists(),
                    status == JobResultStatusChoices.STATUS_FAILURE,
                )
