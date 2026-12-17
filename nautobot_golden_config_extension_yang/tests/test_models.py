"""Test the app's models."""

from django.core.exceptions import ValidationError
from nautobot.apps.testing import ModelTestCases
from nautobot.dcim.models import DeviceType, SoftwareVersion

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.tests import fixtures


class TestYangModule(ModelTestCases.BaseModelTestCase):
    """Test YangModule."""

    model = models.YangModule

    @classmethod
    def setUpTestData(cls):
        fixtures.create_modules()

    def test_conflicting_revisions_lists_same_revision_with_other_source(self):
        first, second = models.YangModule.objects.filter(name="openconfig-system")
        self.assertQuerySetEqual(first.conflicting_revisions, [second])
        self.assertFalse(models.YangModule.objects.get(name="openconfig-types").conflicting_revisions.exists())


class TestYangSchema(ModelTestCases.BaseModelTestCase):
    """Test YangSchema."""

    model = models.YangSchema

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_one_general_schema_per_software_version(self):
        version = SoftwareVersion.objects.get(version="26.7.2")
        duplicate = models.YangSchema(
            software_version=version, protocol=choices.ProtocolChoices.GNMI, fingerprint="f" * 64
        )
        with self.assertRaises(ValidationError):
            duplicate.validated_save()
        device_type = DeviceType.objects.create(manufacturer=version.platform.manufacturer, model="7250 IXR-6e")
        duplicate.device_type = device_type
        duplicate.validated_save()
        self.assertEqual(str(duplicate), f"{version} ({device_type})")
        self.assertEqual(str(models.YangSchema.objects.get(software_version=version, device_type=None)), str(version))

    def test_in_scope_modules_are_the_entries_with_a_source(self):
        with_source, without_source = (
            models.YangSchema.objects.get(software_version__version=version, device_type=None)
            for version in ("26.7.2", "25.10.5")
        )
        self.assertQuerySetEqual(
            with_source.in_scope_modules(), models.YangModule.objects.filter(name="srl_nokia-system")
        )
        self.assertFalse(without_source.in_scope_modules().exists())
        with_source.modules[0]["features"] = ["timeout"]
        self.assertEqual(with_source.features, {"timeout"})
