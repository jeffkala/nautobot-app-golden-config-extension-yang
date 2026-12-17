"""Test the app's filter sets."""

from nautobot.apps.testing import FilterTestCases

from nautobot_golden_config_extension_yang import filters, models
from nautobot_golden_config_extension_yang.tests import fixtures


class YangModuleFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangModule filters."""

    queryset = models.YangModule.objects.all()
    filterset = filters.YangModuleFilterSet
    generic_filter_tests = (("name",), ("revision",), ("sha256",))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_modules()

    def test_q_search(self):
        self.assertEqual(self.filterset({"q": "srl_nokia"}, self.queryset).qs.count(), 1)
        self.assertEqual(self.filterset({"q": "2024-09"}, self.queryset).qs.count(), 2)


class YangSchemaFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangSchema filters."""

    queryset = models.YangSchema.objects.all()
    filterset = filters.YangSchemaFilterSet
    generic_filter_tests = (("fingerprint",), ("protocol",), ("platform", "software_version__platform__name"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_q_search(self):
        for value, count in (("25.", 2), ("nokia_srl_old", 1), ("no-such", 0)):
            with self.subTest(value=value):
                self.assertEqual(self.filterset({"q": value}, self.queryset).qs.count(), count)
