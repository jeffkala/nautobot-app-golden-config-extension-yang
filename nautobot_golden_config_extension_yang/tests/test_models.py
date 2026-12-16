"""Test the app's models."""

from django.core.exceptions import ValidationError
from nautobot.apps.testing import ModelTestCases, TestCase
from nautobot.dcim.models import DeviceType, SoftwareVersion
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule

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

    def test_module_without_source_has_no_conflicts(self):
        module = models.YangModule.objects.get(name="srl_nokia-system")
        self.assertFalse(module.conflicting_revisions.exists())


class TestSchemaSet(ModelTestCases.BaseModelTestCase):
    """Test SchemaSet."""

    model = models.SchemaSet

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()


class TestSchemaBinding(ModelTestCases.BaseModelTestCase):
    """Test SchemaBinding."""

    model = models.SchemaBinding

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()

    def test_second_binding_without_device_type_is_rejected(self):
        existing = models.SchemaBinding.objects.first()
        duplicate = models.SchemaBinding(
            software_version=existing.software_version, protocol=existing.protocol, schema_set=existing.schema_set
        )
        with self.assertRaises(ValidationError):
            duplicate.validated_save()

    def test_device_type_binding_coexists_with_default(self):
        existing = models.SchemaBinding.objects.first()
        binding = models.SchemaBinding(
            software_version=existing.software_version,
            protocol=existing.protocol,
            device_type=DeviceType.objects.first(),
            schema_set=existing.schema_set,
        )
        binding.validated_save()
        self.assertEqual(models.SchemaBinding.objects.filter(software_version=existing.software_version).count(), 2)


class TestModuleAdoption(TestCase):
    """Test ModuleAdoption."""

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()

    def test_adopting_stamps_adopted_at(self):
        adoption = models.ModuleAdoption.objects.first()
        self.assertIsNone(adoption.adopted_at)
        adoption.status = choices.AdoptionStatusChoices.ADOPTED
        adoption.validated_save()
        self.assertIsNotNone(adoption.adopted_at)


class TestYangRuleExtension(ModelTestCases.BaseModelTestCase):
    """Test YangRuleExtension."""

    model = models.YangRuleExtension

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()

    def test_cli_rule_is_rejected(self):
        platform = SoftwareVersion.objects.first().platform
        feature = ComplianceFeature.objects.create(name="aaa", slug="aaa")
        rule = ComplianceRule.objects.create(
            feature=feature,
            platform=platform,
            config_type=ComplianceRuleConfigTypeChoice.TYPE_CLI,
            match_config="aaa",
        )
        extension = models.YangRuleExtension(compliance_rule=rule, canonical_path="openconfig-system:system/aaa")
        with self.assertRaises(ValidationError) as error:
            extension.validated_save()
        self.assertIn("compliance_rule", error.exception.message_dict)


class TestYangPlatformSetting(ModelTestCases.BaseModelTestCase):
    """Test YangPlatformSetting."""

    model = models.YangPlatformSetting

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
