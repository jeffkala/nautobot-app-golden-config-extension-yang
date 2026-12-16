"""Test the app's UI views."""

from nautobot.apps.testing import ViewTestCases
from nautobot.dcim.models import Manufacturer, Platform, SoftwareVersion
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule

from nautobot_golden_config_extension_yang import choices, models
from nautobot_golden_config_extension_yang.tests import fixtures


class DiscoveredViewTestMixin:  # pylint: disable=too-few-public-methods
    """Setup shared by the views for records discovery writes."""

    @classmethod
    def setUpTestData(cls):  # pylint: disable=invalid-name
        """Create the records and unreferenced spares for the delete tests."""
        fixtures.create_all()
        fixtures.create_spares()


DISCOVERED_VIEW_TESTS = (
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.GetObjectNotesViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
)


class YangModuleViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """YangModule views."""

    model = models.YangModule


class SchemaSetViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """SchemaSet views."""

    model = models.SchemaSet


class SchemaMemberViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """SchemaMember views."""

    model = models.SchemaMember


class TrackedPathViewTest(DiscoveredViewTestMixin, *DISCOVERED_VIEW_TESTS):  # pylint: disable=too-many-ancestors
    """TrackedPath views."""

    model = models.TrackedPath


class SchemaBindingViewTest(ViewTestCases.PrimaryObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """SchemaBinding views."""

    model = models.SchemaBinding

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        fixtures.create_spares()
        version = SoftwareVersion.objects.first()
        cls.form_data = {
            "software_version": version.pk,
            "protocol": choices.ProtocolChoices.NETCONF,
            "schema_set": models.SchemaSet.objects.first().pk,
        }
        cls.update_data = cls.form_data
        cls.bulk_edit_data = {"schema_set": models.SchemaSet.objects.get(fingerprint__startswith="spare0").pk}


class ModuleAdoptionViewTest(ViewTestCases.OrganizationalObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """ModuleAdoption views."""

    model = models.ModuleAdoption

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        schema_set, module = fixtures.unused_adoption_pairs()[0]
        cls.form_data = {
            "schema_set": schema_set.pk,
            "module": module.pk,
            "status": choices.AdoptionStatusChoices.ADOPTED,
            "note": "Used for NTP rules.",
        }
        cls.update_data = cls.form_data
        cls.bulk_edit_data = {"status": choices.AdoptionStatusChoices.IGNORED}


class YangRuleExtensionViewTest(ViewTestCases.PrimaryObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """YangRuleExtension views."""

    model = models.YangRuleExtension

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        feature = ComplianceFeature.objects.create(name="logging", slug="logging")
        rule = ComplianceRule.objects.create(
            feature=feature, platform=Platform.objects.first(), config_type=ComplianceRuleConfigTypeChoice.TYPE_JSON
        )
        cls.form_data = {
            "compliance_rule": rule.pk,
            "canonical_path": "openconfig-system:system/logging/remote-servers",
            "protocol": choices.ProtocolChoices.GNMI,
        }
        cls.update_data = cls.form_data
        cls.bulk_edit_data = {"protocol": choices.ProtocolChoices.NETCONF}


class YangPlatformSettingViewTest(ViewTestCases.PrimaryObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting views."""

    model = models.YangPlatformSetting

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
        platform = Platform.objects.create(name="view-platform", manufacturer=Manufacturer.objects.first())
        cls.form_data = {
            "platform": platform.pk,
            "default_protocol": choices.ProtocolChoices.NETCONF,
            "overridden": True,
        }
        cls.update_data = cls.form_data
        cls.bulk_edit_data = {"default_protocol": choices.ProtocolChoices.RESTCONF}
