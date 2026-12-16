"""Test pre-flight validation of intended data, and the job around it."""

import json
from unittest import mock

from django.contrib.auth import get_user_model
from nautobot.apps.testing import TestCase, TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job
from nautobot_golden_config.models import GoldenConfig
from yang_adapters.schema import compile_modules

from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery
from nautobot_golden_config_extension_yang.preflight import preflight
from nautobot_golden_config_extension_yang.tests import fixtures
from nautobot_golden_config_extension_yang.tests.test_discovery import (
    CATALOG,
    DEVIATIONS,
    SYSTEM_V1,
    SYSTEM_V2,
    TYPES,
    factory,
)

VALID = {"lab-sys:system": {"hostname": "lab0"}, "vendor-x:other": {"anything": 1}}
BANNER = {"lab-sys:system": {"hostname": "lab0", "login-banner": "Authorized only"}}


class PreflightTest(TestCase):
    """Only members of compiled modules are validated; the rest are out of scope."""

    def compiled(self, system):
        """Compile lab-types and `system`."""
        return compile_modules({"lab-types": TYPES, "lab-sys": system}, {"lab-types": (), "lab-sys": ()})

    def test_members_are_validated_or_out_of_scope(self):
        cases = (
            ("valid, other module out of scope", SYSTEM_V1, VALID, ["lab-sys:system"], ["vendor-x:other"], []),
            ("leaf missing in old release", SYSTEM_V1, BANNER, ["lab-sys:system"], [], ["lab-sys:system"]),
            ("leaf present in new release", SYSTEM_V2, BANNER, ["lab-sys:system"], [], []),
            (
                "bad type",
                SYSTEM_V1,
                {"lab-sys:system": {"hostname": "x" * 65}},
                ["lab-sys:system"],
                [],
                ["lab-sys:system"],
            ),
        )
        for name, system, data, validated, out_of_scope, invalid in cases:
            with self.subTest(name), self.compiled(system) as compiled:
                result = preflight(json.dumps(data), compiled)
                self.assertEqual(result.validated, validated)
                self.assertEqual(result.out_of_scope, out_of_scope)
                self.assertEqual(sorted(result.errors), invalid)

    def test_non_object_is_rejected(self):
        with self.compiled(SYSTEM_V1) as compiled, self.assertRaises(ValueError):
            preflight("[]", compiled)


@mock.patch("nautobot_golden_config_extension_yang.discovery.catalog_paths", return_value=CATALOG)
class PreflightJobTest(TransactionTestCase):
    """The job validates against the target release and fails on invalid data."""

    def setUp(self):
        super().setUp()
        _, self.devices = fixtures.create_lab_devices()
        self.user = get_user_model().objects.create_superuser(username="preflight-user")
        self.job = Job.objects.get(job_class_name="PreflightIntended")
        self.job.enabled = True
        self.job.save()

    def test_validates_against_the_target_release(self, _catalog):
        for device, system in ((self.devices[0], SYSTEM_V1), (self.devices[1], SYSTEM_V2)):
            sources = {"lab-types": TYPES, "lab-sys": system, "lab-dev": DEVIATIONS}
            SchemaDiscovery(adapter_factory=factory(sources)).run(device)
        GoldenConfig.objects.create(device=self.devices[0], intended_config=json.dumps(BANNER))
        # 2.0 has the login-banner leaf the intent sets; 1.0 does not.
        for target, status in (
            (self.devices[1], JobResultStatusChoices.STATUS_SUCCESS),
            (self.devices[0], JobResultStatusChoices.STATUS_FAILURE),
        ):
            with self.subTest(target=target.software_version.version):
                result = run_job_for_testing(
                    self.job,
                    username=self.user.username,
                    job_kwargs={"devices": [self.devices[0].pk], "target_software_version": target.software_version.pk},
                )
                self.assertEqual(result.status, status, result.traceback)
                self.assertEqual(
                    result.job_log_entries.filter(message__contains="login-banner").exists(),
                    status == JobResultStatusChoices.STATUS_FAILURE,
                )
