"""Test the app's models."""

import importlib

from django.apps import apps as django_apps
from django.core.exceptions import ValidationError
from nautobot.apps.testing import ModelTestCases, TestCase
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

    def test_source_modules_are_the_entries_with_a_source(self):
        with_source, without_source = (
            models.YangSchema.objects.get(software_version__version=version, device_type=None)
            for version in ("26.7.2", "25.10.5")
        )
        self.assertQuerySetEqual(
            with_source.source_modules(), models.YangModule.objects.filter(name="srl_nokia-system")
        )
        self.assertFalse(without_source.source_modules().exists())
        with_source.modules[0]["features"] = ["timeout"]
        self.assertEqual(with_source.features, {"timeout"})


class TestYangPath(ModelTestCases.BaseModelTestCase):
    """Test YangPath."""

    model = models.YangPath

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_path_index_is_built_from_the_rows(self):
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        index = yang_schema.path_index()
        leaf = index["srl_nokia-system:system/name0"]
        self.assertEqual(
            (leaf.kind, leaf.config, leaf.type, leaf.module, leaf.description),
            ("leaf", True, "string", "srl_nokia-system", "Name 0 of the system."),
        )
        self.assertIsNone(index["srl_nokia-system:system"].type)

    def test_paths_go_with_their_schema(self):
        yang_schema = models.YangSchema.objects.get(software_version__version="26.7.2", device_type=None)
        yang_schema.delete()
        self.assertFalse(models.YangPath.objects.filter(yang_schema=yang_schema.pk).exists())
        self.assertTrue(models.YangPath.objects.exists())


class TestYangPathParentMigration(TestCase):
    """The data migration links paths stored before paths had parents."""

    def test_parents_are_set_from_the_paths(self):
        fixtures.create_schemas()
        models.YangPath.objects.update(parent=None)
        migration = importlib.import_module(
            "nautobot_golden_config_extension_yang.migrations.0004_yangpath_parent_data"
        )
        migration.set_parents(django_apps, None)
        leaf = models.YangPath.objects.get(path="srl_nokia-system:system/name0")
        self.assertEqual(leaf.parent.path, "srl_nokia-system:system")
        self.assertEqual(leaf.parent.yang_schema, leaf.yang_schema)
        self.assertFalse(models.YangPath.objects.filter(path="srl_nokia-system:system", parent__isnull=False).exists())
        migration.clear_parents(django_apps, None)
        self.assertFalse(models.YangPath.objects.filter(parent__isnull=False).exists())
