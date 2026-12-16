"""Test the app's filter sets."""

from nautobot.apps.testing import FilterTestCases

from nautobot_golden_config_extension_yang import filters, models
from nautobot_golden_config_extension_yang.tests import fixtures


class YangModuleFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangModule filters."""

    queryset = models.YangModule.objects.all()
    filterset = filters.YangModuleFilterSet
    generic_filter_tests = (("name",), ("revision",), ("namespace",), ("sha256",))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_modules()

    def test_q_search(self):
        self.assertEqual(self.filterset({"q": "srl_nokia"}, self.queryset).qs.count(), 1)


class SchemaSetFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """SchemaSet filters."""

    queryset = models.SchemaSet.objects.all()
    filterset = filters.SchemaSetFilterSet
    generic_filter_tests = (("fingerprint",), ("protocol",))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()

    def test_q_search_fingerprint_prefix(self):
        self.assertEqual(self.filterset({"q": "1111"}, self.queryset).qs.count(), 1)


class SchemaMemberFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """SchemaMember filters."""

    queryset = models.SchemaMember.objects.all()
    filterset = filters.SchemaMemberFilterSet
    generic_filter_tests = (("schema_set", "schema_set__id"), ("module", "module__id"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()


class SchemaBindingFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """SchemaBinding filters."""

    queryset = models.SchemaBinding.objects.all()
    filterset = filters.SchemaBindingFilterSet
    generic_filter_tests = (
        ("software_version", "software_version__id"),
        ("schema_set", "schema_set__id"),
        ("platform", "software_version__platform__id"),
        ("platform", "software_version__platform__name"),
    )

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()


class ModuleAdoptionFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """ModuleAdoption filters."""

    queryset = models.ModuleAdoption.objects.all()
    filterset = filters.ModuleAdoptionFilterSet
    generic_filter_tests = (("schema_set", "schema_set__id"), ("module", "module__id"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()


class TrackedPathFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """TrackedPath filters."""

    queryset = models.TrackedPath.objects.all()
    filterset = filters.TrackedPathFilterSet
    generic_filter_tests = (("canonical_path",), ("schema_set", "schema_set__id"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schema_sets()


class YangRuleExtensionFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangRuleExtension filters."""

    queryset = models.YangRuleExtension.objects.all()
    filterset = filters.YangRuleExtensionFilterSet
    generic_filter_tests = (
        ("canonical_path",),
        ("compliance_rule", "compliance_rule__id"),
        ("platform", "compliance_rule__platform__name"),
    )

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()


class YangPlatformSettingFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangPlatformSetting filters."""

    queryset = models.YangPlatformSetting.objects.all()
    filterset = filters.YangPlatformSettingFilterSet
    generic_filter_tests = (("platform", "platform__id"), ("platform", "platform__name"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_all()
