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

    def test_adopted_at_follows_the_status(self):
        adoption = models.ModuleAdoption.objects.first()
        self.assertIsNone(adoption.adopted_at)
        adoption.status = choices.AdoptionStatusChoices.ADOPTED
        adoption.validated_save()
        self.assertIsNotNone(adoption.adopted_at)
        adoption.status = choices.AdoptionStatusChoices.IGNORED
        adoption.validated_save()
        self.assertIsNone(adoption.adopted_at)

    def test_module_must_be_a_member(self):
        members = set(models.SchemaMember.objects.values_list("schema_set", "module"))
        schema_set, module = next(
            (schema_set, module)
            for schema_set in models.SchemaSet.objects.all()
            for module in models.YangModule.objects.all()
            if (schema_set.pk, module.pk) not in members
        )
        with self.assertRaises(ValidationError) as error:
            models.ModuleAdoption(schema_set=schema_set, module=module).validated_save()
        self.assertIn("is not a module of", " ".join(error.exception.message_dict["module"]))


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

    def test_settings_are_validated(self):
        platform = SoftwareVersion.objects.first().platform
        feature = ComplianceFeature.objects.create(name="aaa", slug="aaa")
        rule = fixtures.yang_rule(feature, platform, "openconfig-system:system/aaa")
        cases = (
            ({"canonical_path": "openconfig-system:system/ntp"}, "canonical_path", "is not the rule's path"),
            ({"canonical_path": "system[x"}, "canonical_path", "Unbalanced"),
            ({"normalize_options": {"strip": True}}, "normalize_options", "Unknown options: strip"),
            ({"normalize_options": {"mask_secrets": "yes"}}, "normalize_options", "true or false"),
            ({"normalize_options": {"secret_leaves": "password"}}, "normalize_options", "list of leaf names"),
            ({"ignore_paths": "config"}, "ignore_paths", "list of paths"),
        )
        for fields, field, message in cases:
            with self.subTest(fields=fields), self.assertRaises(ValidationError) as error:
                models.YangRuleExtension(compliance_rule=rule, **fields).validated_save()
            self.assertIn(message, " ".join(error.exception.message_dict[field]))

    def test_rule_needs_custom_compliance(self):
        platform = SoftwareVersion.objects.first().platform
        feature = ComplianceFeature.objects.create(name="aaa", slug="aaa")
        rule = fixtures.yang_rule(feature, platform, "openconfig-system:system/aaa", custom_compliance=False)
        with self.assertRaises(ValidationError) as error:
            models.YangRuleExtension(compliance_rule=rule).validated_save()
        self.assertIn("Turn on Custom Compliance", " ".join(error.exception.message_dict["compliance_rule"]))
        rule.refresh_from_db()
        self.assertFalse(rule.custom_compliance)


class TestYangPlatformSetting(ModelTestCases.BaseModelTestCase):
    """Test YangPlatformSetting."""

    model = models.YangPlatformSetting

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
