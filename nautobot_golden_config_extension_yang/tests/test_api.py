"""Test the app's REST API."""

from django.contrib.contenttypes.models import ContentType
from django.urls import reverse
from nautobot.apps.testing import APIViewTestCases
from nautobot.extras.models import Tag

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

    def _url(self, action, **kwargs):
        return reverse(
            f"plugins-api:nautobot_golden_config_extension_yang-api:{self.model._meta.model_name}-{action}",
            kwargs=kwargs,
        )


class TaggableAPITestMixin(DiscoveredAPITestMixin):
    """Discovery writes these records; the API refuses to create them, and changes only their tags and custom fields."""

    # A field discovery writes, and a value an update tries to give it.
    discovered_field = {}

    def test_create_is_not_allowed(self):
        self.add_permissions(f"nautobot_golden_config_extension_yang.add_{self.model._meta.model_name}")
        self.assertHttpStatus(self.client.post(self._url("list"), {}, format="json", **self.header), 405)

    def test_update_changes_only_tags(self):
        self.add_permissions(
            f"nautobot_golden_config_extension_yang.change_{self.model._meta.model_name}", "extras.view_tag"
        )
        tag = Tag.objects.create(name="Reviewed")
        tag.content_types.add(ContentType.objects.get_for_model(self.model))
        instance = self.model.objects.first()
        field, value = next(iter(self.discovered_field.items()))
        before = getattr(instance, field)
        response = self.client.patch(
            self._url("detail", pk=instance.pk),
            {"tags": [tag.pk], field: value},
            format="json",
            **self.header,
        )
        self.assertHttpStatus(response, 200)
        instance.refresh_from_db()
        self.assertEqual(list(instance.tags.all()), [tag])
        self.assertEqual(getattr(instance, field), before)

    def test_notes_can_be_added(self):
        self.add_permissions(
            f"nautobot_golden_config_extension_yang.view_{self.model._meta.model_name}", "extras.add_note"
        )
        instance = self.model.objects.first()
        response = self.client.post(
            self._url("notes", pk=instance.pk), {"note": "Checked by hand."}, format="json", **self.header
        )
        self.assertHttpStatus(response, 201)
        self.assertEqual(instance.notes.get().note, "Checked by hand.")


class YangModuleAPITest(  # pylint: disable=too-many-ancestors
    TaggableAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """YangModule API."""

    model = models.YangModule
    discovered_field = {"revision": "1999-01-01"}


class YangSchemaAPITest(  # pylint: disable=too-many-ancestors
    TaggableAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
    APIViewTestCases.DeleteObjectViewTestCase,
):
    """YangSchema API."""

    model = models.YangSchema
    choices_fields = ("protocol", "compile_status")
    discovered_field = {"compile_status": "error"}


class YangPathAPITest(  # pylint: disable=too-many-ancestors
    DiscoveredAPITestMixin,
    APIViewTestCases.GetObjectViewTestCase,
    APIViewTestCases.ListObjectsViewTestCase,
):
    """YangPath API: read-only, because discovery replaces the rows."""

    model = models.YangPath

    def test_create_and_update_are_not_allowed(self):
        self.add_permissions("nautobot_golden_config_extension_yang.add_yangpath")
        self.assertHttpStatus(self.client.post(self._url("list"), {}, format="json", **self.header), 405)
        self.add_permissions("nautobot_golden_config_extension_yang.change_yangpath")
        detail_url = self._url("detail", pk=models.YangPath.objects.first().pk)
        self.assertHttpStatus(self.client.patch(detail_url, {}, format="json", **self.header), 405)
        self.assertHttpStatus(self.client.put(detail_url, {}, format="json", **self.header), 405)

    def test_delete_is_not_allowed(self):
        self.add_permissions("nautobot_golden_config_extension_yang.delete_yangpath")
        detail_url = reverse(
            "plugins-api:nautobot_golden_config_extension_yang-api:yangpath-detail",
            kwargs={"pk": models.YangPath.objects.first().pk},
        )
        self.assertHttpStatus(self.client.delete(detail_url, **self.header), 405)
