"""Test the app's REST API."""

from django.urls import reverse
from nautobot.apps.testing import APIViewTestCases

from nautobot_golden_config_extension_yang import models
from nautobot_golden_config_extension_yang.tests import fixtures

# `sha256` is a hash of public YANG source, not a credential; it appears wherever a module is serialized.
VERBOTEN_STRINGS = tuple(word for word in APIViewTestCases.GetObjectViewTestCase.VERBOTEN_STRINGS if word != "sha256")


class DiscoveredAPITestMixin:  # pylint: disable=too-few-public-methods
    """Setup shared by the read-and-delete endpoints, which discovery owns."""

    VERBOTEN_STRINGS = VERBOTEN_STRINGS

    @classmethod
    def setUpTestData(cls):  # pylint: disable=invalid-name
        """Create the records."""
        fixtures.create_schemas()

    def test_create_and_update_are_not_allowed(self):
        self.add_permissions(f"nautobot_golden_config_extension_yang.add_{self.model._meta.model_name}")
        list_url = reverse(f"plugins-api:nautobot_golden_config_extension_yang-api:{self.model._meta.model_name}-list")
        self.assertHttpStatus(self.client.post(list_url, {}, format="json", **self.header), 405)
        self.add_permissions(f"nautobot_golden_config_extension_yang.change_{self.model._meta.model_name}")
        detail_url = reverse(
            f"plugins-api:nautobot_golden_config_extension_yang-api:{self.model._meta.model_name}-detail",
            kwargs={"pk": self.model.objects.first().pk},
        )
        self.assertHttpStatus(self.client.patch(detail_url, {}, format="json", **self.header), 405)
        self.assertHttpStatus(self.client.put(detail_url, {}, format="json", **self.header), 405)


class YangModuleAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """YangModule API."""

    model = models.YangModule


class YangSchemaAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """YangSchema API."""

    model = models.YangSchema
    choices_fields = ("protocol", "compile_status")


class YangPathAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
):
    """YangPath API: read-only, because discovery replaces the rows."""

    model = models.YangPath

    def test_delete_is_not_allowed(self):
        self.add_permissions("nautobot_golden_config_extension_yang.delete_yangpath")
        detail_url = reverse(
            "plugins-api:nautobot_golden_config_extension_yang-api:yangpath-detail",
            kwargs={"pk": models.YangPath.objects.first().pk},
        )
        self.assertHttpStatus(self.client.delete(detail_url, **self.header), 405)
