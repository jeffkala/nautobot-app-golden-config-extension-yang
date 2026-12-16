"""Run the discovery job against the SR Linux lab (read-only toward the devices)."""

import os
import unittest

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.dcim.models import Device, DeviceType, Location, LocationType, Manufacturer, Platform, SoftwareVersion
from nautobot.extras.choices import JobResultStatusChoices, SecretsGroupAccessTypeChoices, SecretsGroupSecretTypeChoices
from nautobot.extras.models import Job, Role, Secret, SecretsGroup, SecretsGroupAssociation, Status
from nautobot.ipam.models import IPAddress, Namespace, Prefix

from nautobot_golden_config_extension_yang import choices, models

# Must match lab/topology.clab.yml: srl1 runs the previous tag, srl2 the current one.
CURRENT = os.getenv("SRL_TAG", "26.7.2")
PREVIOUS = os.getenv("SRL_TAG_PREVIOUS", "25.10.5")
NODES = {"srl1": ("172.24.24.11/24", PREVIOUS), "srl2": ("172.24.24.12/24", CURRENT)}
NTP_KEYS = "openconfig-system:system/ntp/ntp-keys"


def lab_secrets_group():
    """A Secrets Group reading the lab credentials from environment variables."""
    secrets_group = SecretsGroup.objects.create(name="YANG Lab Credentials")
    for secret_type, variable in (
        (SecretsGroupSecretTypeChoices.TYPE_USERNAME, "NAUTOBOT_YANG_LAB_USERNAME"),
        (SecretsGroupSecretTypeChoices.TYPE_PASSWORD, "NAUTOBOT_YANG_LAB_PASSWORD"),
    ):
        secret = Secret.objects.create(
            name=variable, provider="environment-variable", parameters={"variable": variable}
        )
        SecretsGroupAssociation.objects.create(
            secrets_group=secrets_group,
            secret=secret,
            secret_type=secret_type,
            access_type=SecretsGroupAccessTypeChoices.TYPE_GENERIC,
        )
    return secrets_group


@unittest.skipUnless(os.getenv("GC_EXTENSION_YANG_LAB") == "1", "Set GC_EXTENSION_YANG_LAB=1 to run lab tests.")
class DiscoverSchemasLabTest(TransactionTestCase):
    """Discover both lab releases over NETCONF and gNMI through the job."""

    def setUp(self):
        super().setUp()
        active = Status.objects.get(name="Active")
        device_ct = ContentType.objects.get_for_model(Device)
        location_type = LocationType.objects.create(name="Lab")
        location_type.content_types.add(device_ct)
        location = Location.objects.create(name="YANG Lab", location_type=location_type, status=active)
        manufacturer = Manufacturer.objects.create(name="Nokia")
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model="7220 IXR-D2L")
        role = Role.objects.create(name="Lab Router")
        role.content_types.add(device_ct)
        self.platform = Platform.objects.create(
            name="Nokia SR Linux", manufacturer=manufacturer, network_driver="nokia_srl"
        )
        secrets_group = lab_secrets_group()
        namespace = Namespace.objects.get(name="Global")
        Prefix.objects.create(prefix="172.24.24.0/24", namespace=namespace, status=active)
        self.versions = {}
        for name, (address, version) in NODES.items():
            self.versions[version] = SoftwareVersion.objects.create(
                platform=self.platform, version=version, status=active
            )
            device = Device.objects.create(
                name=name,
                location=location,
                device_type=device_type,
                role=role,
                platform=self.platform,
                status=active,
                secrets_group=secrets_group,
                software_version=self.versions[version],
            )
            device.primary_ip4 = IPAddress.objects.create(address=address, namespace=namespace, status=active)
            device.save()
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
