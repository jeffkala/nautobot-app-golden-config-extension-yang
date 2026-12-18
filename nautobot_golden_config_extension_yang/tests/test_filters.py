"""Test the app's filter sets."""

from nautobot.apps.testing import FilterTestCases

from nautobot_golden_config_extension_yang import choices, filters, models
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
    generic_filter_tests = (
        ("fingerprint",),
        ("protocol",),
        ("platform", "software_version__platform__name"),
        ("software_version", "software_version__id"),
    )

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_q_search(self):
        for value, count in (("25.", 2), ("nokia_srl_old", 1), ("no-such", 0)):
            with self.subTest(value=value):
                self.assertEqual(self.filterset({"q": value}, self.queryset).qs.count(), count)

    def test_compile_status(self):
        failed = models.YangSchema.objects.filter(device_type__isnull=False).first()
        failed.compile_status = choices.CompileStatusChoices.ERROR
        failed.validated_save()
        self.assertQuerysetEqualAndNotEmpty(
            self.filterset({"compile_status": [choices.CompileStatusChoices.ERROR]}, self.queryset).qs,
            self.queryset.filter(pk=failed.pk),
        )

    def test_device_type(self):
        yang_schema = self.queryset.get(device_type__isnull=False)
        self.assertQuerysetEqualAndNotEmpty(
            self.filterset({"device_type": [yang_schema.device_type.pk]}, self.queryset).qs,
            self.queryset.filter(pk=yang_schema.pk),
        )

    def test_has_device_type(self):
        for value, expected in (
            (True, self.queryset.filter(device_type__isnull=False)),
            (False, self.queryset.filter(device_type__isnull=True)),
        ):
            with self.subTest(value=value):
                self.assertQuerysetEqualAndNotEmpty(
                    self.filterset({"has_device_type": value}, self.queryset).qs, expected
                )


class YangPathFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """YangPath filters."""

    queryset = models.YangPath.objects.all()
    filterset = filters.YangPathFilterSet
    generic_filter_tests = (
        ("path",),
        ("kind",),
        ("yang_schema", "yang_schema__id"),
        ("software_version", "yang_schema__software_version__id"),
        ("platform", "yang_schema__software_version__platform__name"),
        ("parent", "parent__id"),
    )

    @classmethod
    def setUpTestData(cls):
        fixtures.create_schemas()

    def test_subtree_is_a_path_and_everything_below_it_in_its_schema(self):
        root = models.YangPath.objects.get(
            path="srl_nokia-system:system", yang_schema__software_version__version="26.7.2"
        )
        self.assertQuerySetEqual(
            self.filterset({"subtree": [root.pk]}, self.queryset).qs,
            models.YangPath.objects.filter(yang_schema=root.yang_schema),
            ordered=False,
        )

    def test_max_depth_counts_levels_from_the_top(self):
        self.assertQuerySetEqual(
            self.filterset({"max_depth": 1}, self.queryset).qs,
            models.YangPath.objects.filter(parent=None),
            ordered=False,
        )
        self.assertEqual(self.filterset({"max_depth": 2}, self.queryset).qs.count(), self.queryset.count())

    def test_q_searches_paths_and_descriptions(self):
        for value, count in (("name1", 1), ("Name 2 of", 1), ("srl_nokia-system:system", 7), ("no-such", 0)):
            with self.subTest(value=value):
                self.assertEqual(self.filterset({"q": value}, self.queryset).qs.count(), count)
