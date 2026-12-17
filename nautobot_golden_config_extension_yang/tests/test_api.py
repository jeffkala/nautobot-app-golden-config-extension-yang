"""Test the app's REST API."""

from django.contrib.contenttypes.models import ContentType
from nautobot.apps.testing import APIViewTestCases
from nautobot.dcim.models import Manufacturer, Platform, SoftwareVersion
from nautobot.users.models import ObjectPermission
from nautobot_golden_config.models import ComplianceFeature

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.tests import fixtures

# `sha256` is a hash of public YANG source, not a credential; it appears wherever a module is serialized.
VERBOTEN_STRINGS = tuple(word for word in APIViewTestCases.GetObjectViewTestCase.VERBOTEN_STRINGS if word != "sha256")


class DiscoveredAPITestMixin:  # pylint: disable=too-few-public-methods
    """Setup shared by the read-and-delete endpoints."""

    VERBOTEN_STRINGS = VERBOTEN_STRINGS

    @classmethod
    def setUpTestData(cls):  # pylint: disable=invalid-name
        """Create the records and unreferenced spares for the delete tests."""
        fixtures.create_all()
        fixtures.create_spares()


class YangModuleAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """YangModule API."""

    model = models.YangModule
    choices_fields = ("origin",)


class SchemaSetAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """SchemaSet API."""

    model = models.SchemaSet
    choices_fields = ("protocol", "compile_status")


class SchemaMemberAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """SchemaMember API."""

    model = models.SchemaMember


class TrackedPathAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """TrackedPath API."""

    model = models.TrackedPath
    choices_fields = ("node_kind", "status")


class SchemaBindingAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """SchemaBinding API."""

    model = models.SchemaBinding
    choices_fields = ("protocol",)

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        schema_set = models.SchemaSet.objects.first()
        cls.create_data = [
            {"software_version": version.pk, "protocol": choices.ProtocolChoices.NETCONF, "schema_set": schema_set.pk}
            for version in SoftwareVersion.objects.all()
        ]
        cls.update_data = {"schema_set": models.SchemaSet.objects.last().pk}
        cls.bulk_update_data = {"schema_set": schema_set.pk}


class ModuleAdoptionAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """ModuleAdoption API."""

    model = models.ModuleAdoption
    choices_fields = ("status",)
    VERBOTEN_STRINGS = VERBOTEN_STRINGS

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        cls.create_data = [
            {"schema_set": schema_set.pk, "module": module.pk, "status": choices.AdoptionStatusChoices.ADOPTED}
            for schema_set, module in fixtures.unused_adoption_pairs()[:3]
        ]
        cls.update_data = {"status": choices.AdoptionStatusChoices.IGNORED, "note": "Not used for rules."}
        cls.bulk_update_data = {"status": choices.AdoptionStatusChoices.ADOPTED}

    def test_create_records_adopting_user(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_moduleadoption",
            "nautobot_golden_config_extension_yang.view_schemaset",
            "nautobot_golden_config_extension_yang.view_yangmodule",
        )
        response = self.client.post(self._get_list_url(), self.create_data[0], format="json", **self.header)
        self.assertHttpStatus(response, 201)
        adoption = models.ModuleAdoption.objects.get(pk=response.data["id"])
        self.assertEqual(adoption.adopted_by, self.user)
        self.assertIsNotNone(adoption.adopted_at)

    def test_update_without_status_change_keeps_adopting_user(self):
        self.add_permissions("nautobot_golden_config_extension_yang.change_moduleadoption")
        adoption = models.ModuleAdoption.objects.first()
        response = self.client.patch(
            self._get_detail_url(adoption), {"note": "Reviewed."}, format="json", **self.header
        )
        self.assertHttpStatus(response, 200)
        adoption.refresh_from_db()
        self.assertIsNone(adoption.adopted_by)

    def test_create_respects_permission_constraints(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.view_schemaset",
            "nautobot_golden_config_extension_yang.view_yangmodule",
        )
        permission = ObjectPermission.objects.create(
            name="Ignore only", actions=["add", "view"], constraints={"status": choices.AdoptionStatusChoices.IGNORED}
        )
        permission.object_types.add(ContentType.objects.get_for_model(models.ModuleAdoption))
        permission.users.add(self.user)
        response = self.client.post(self._get_list_url(), self.create_data[0], format="json", **self.header)
        self.assertNotEqual(response.status_code, 201)
        data = self.create_data[0]
        self.assertFalse(
            models.ModuleAdoption.objects.filter(schema_set=data["schema_set"], module=data["module"]).exists()
        )


class YangRuleExtensionAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """YangRuleExtension API."""

    model = models.YangRuleExtension
    choices_fields = ("protocol",)

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        feature = ComplianceFeature.objects.create(name="logging", slug="logging")
        rules = [
            fixtures.yang_rule(feature, platform, "openconfig-system:system/logging/remote-servers")
            for platform in Platform.objects.all()
        ]
        cls.create_data = [
            {"compliance_rule": rule.pk, "canonical_path": "openconfig-system:system/logging/remote-servers"}
            for rule in rules
        ]
        cls.update_data = {"protocol": choices.ProtocolChoices.NETCONF, "ignore_paths": ["config/source-address"]}
        cls.bulk_update_data = {"protocol": choices.ProtocolChoices.GNMI}


class YangPlatformSettingAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting API."""

    model = models.YangPlatformSetting
    choices_fields = ("default_protocol",)

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        manufacturer = Manufacturer.objects.first()
        cls.create_data = [
            {
                "platform": Platform.objects.create(name=f"api-{index}", manufacturer=manufacturer).pk,
                "default_protocol": "netconf",
            }
            for index in range(3)
        ]
        cls.update_data = {"default_protocol": choices.ProtocolChoices.NETCONF, "overridden": True}
        cls.bulk_update_data = {"overridden": True}


class YangRuleExtensionSerializerTest(APIViewTestCases.GetObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """YangRuleExtension `ignore_paths` validation."""

    model = models.YangRuleExtension

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()

    def test_ignore_paths(self):
        self.add_permissions("nautobot_golden_config_extension_yang.change_yangruleextension")
        extension = models.YangRuleExtension.objects.first()
        for value, status, expected in (
            (["config/source-address", ""], 200, ["config/source-address"]),
            ("config/source-address", 400, None),
            ([1], 400, None),
        ):
            with self.subTest(value=value):
                response = self.client.patch(
                    self._get_detail_url(extension), {"ignore_paths": value}, format="json", **self.header
                )
                self.assertHttpStatus(response, status)
                if expected is not None:
                    extension.refresh_from_db()
                    self.assertEqual(extension.ignore_paths, expected)
