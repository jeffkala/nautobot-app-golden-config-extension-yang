"""Test drift acceptance (SH-1): model rules, status, API, UI, filters and the drift report."""

from datetime import timedelta

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from nautobot.apps.testing import APIViewTestCases, FilterTestCases, TestCase, ViewTestCases
from nautobot.users.models import ObjectPermission
from nautobot_golden_config.models import ConfigCompliance

from nautobot_golden_config_extension_yang import choices, filters, models
from nautobot_golden_config_extension_yang.tests import fixtures


def _future(days=60):
    return timezone.localdate() + timedelta(days=days)


class DriftAcceptanceModelTest(TestCase):
    """Only drift can be accepted; an acceptance covers the drift as accepted, until it expires."""

    @classmethod
    def setUpTestData(cls):
        cls.results = fixtures.create_compliance_results()

    def test_compliant_results_and_past_days_are_rejected(self):
        compliant = self.results[3]
        compliant.intended = compliant.actual
        compliant.save()
        cases = (
            ({"config_compliance": compliant, "expires": _future()}, "config_compliance"),
            ({"config_compliance": self.results[4], "expires": timezone.localdate()}, "expires"),
        )
        for fields, field in cases:
            with self.subTest(field=field), self.assertRaises(ValidationError) as error:
                models.DriftAcceptance(reason="r", **fields).validated_save()
            self.assertIn(field, error.exception.message_dict)

    def test_status_follows_the_result(self):
        result = self.results[4]
        acceptance = models.DriftAcceptance(config_compliance=result, reason="r", expires=_future())
        acceptance.validated_save()
        self.assertEqual(acceptance.accepted_extra, result.extra)
        self.assertEqual(acceptance.status, choices.DriftAcceptanceStatusChoices.ACTIVE)
        result.intended = {"a": 3, "b": 1}
        result.save()
        acceptance.refresh_from_db()
        self.assertEqual(acceptance.status, choices.DriftAcceptanceStatusChoices.CHANGED)
        result.intended = result.actual
        result.save()
        acceptance.refresh_from_db()
        self.assertEqual(acceptance.status, choices.DriftAcceptanceStatusChoices.RESOLVED)
        result.intended = {"a": 2}
        result.save()
        models.DriftAcceptance.objects.filter(pk=acceptance.pk).update(expires=timezone.localdate() - timedelta(days=1))
        acceptance.refresh_from_db()
        self.assertEqual(acceptance.status, choices.DriftAcceptanceStatusChoices.EXPIRED)

    def test_acceptance_stays_on_its_result(self):
        acceptance = models.DriftAcceptance.objects.first()
        acceptance.config_compliance = self.results[5]
        with self.assertRaises(ValidationError) as error:
            acceptance.validated_save()
        self.assertIn("cannot move", " ".join(error.exception.message_dict["config_compliance"]))


class DriftAcceptanceFilterTestCase(FilterTestCases.FilterTestCase):  # pylint: disable=too-many-ancestors
    """DriftAcceptance filters."""

    queryset = models.DriftAcceptance.objects.all()
    filterset = filters.DriftAcceptanceFilterSet
    generic_filter_tests = (("reason",), ("expires",), ("device", "config_compliance__device__id"))

    @classmethod
    def setUpTestData(cls):
        fixtures.create_compliance_results()


class DriftAcceptanceAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """DriftAcceptance API."""

    model = models.DriftAcceptance

    @classmethod
    def setUpTestData(cls):
        results = fixtures.create_compliance_results()
        cls.create_data = [
            {"config_compliance": result.pk, "reason": "Vendor bug", "expires": _future()} for result in results[3:]
        ]
        cls.update_data = {"reason": "Extended by the CAB", "expires": _future(90)}
        cls.bulk_update_data = {"expires": _future(120)}

    def test_create_records_the_requesting_user(self):
        # The compliance result is looked up with the requester's permissions.
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_driftacceptance", "nautobot_golden_config.view_configcompliance"
        )
        response = self.client.post(self._get_list_url(), self.create_data[0], format="json", **self.header)
        self.assertHttpStatus(response, 201)
        self.assertEqual(models.DriftAcceptance.objects.get(pk=response.data["id"]).accepted_by, self.user)


class DriftAcceptanceViewTest(ViewTestCases.PrimaryObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """DriftAcceptance views."""

    model = models.DriftAcceptance

    @classmethod
    def setUpTestData(cls):
        results = fixtures.create_compliance_results()
        cls.form_data = {
            "config_compliance": results[4].pk,
            "reason": "Waiting for the maintenance window",
            "expires": _future(),
        }
        # An acceptance stays on its result, so edits change only the reason and the expiry.
        cls.update_data = {"reason": "Extended by the CAB", "expires": _future(90)}
        cls.bulk_edit_data = {"expires": _future(120)}

    def test_create_records_the_requesting_user(self):
        self.add_permissions(
            "nautobot_golden_config_extension_yang.add_driftacceptance", "nautobot_golden_config.view_configcompliance"
        )
        response = self.client.post(self._get_url("add"), self.form_data)
        self.assertHttpStatus(response, 302)
        acceptance = models.DriftAcceptance.objects.get(config_compliance=self.form_data["config_compliance"])
        self.assertEqual(acceptance.accepted_by, self.user)


class DriftReportTest(TestCase):
    """The report counts accepted drift apart from unaccepted drift, and the button offers acceptance."""

    @classmethod
    def setUpTestData(cls):
        cls.results = fixtures.create_compliance_results()

    def test_report_and_accept_button(self):
        self.add_permissions(
            "nautobot_golden_config.view_configcompliance", "nautobot_golden_config_extension_yang.view_driftacceptance"
        )
        compliant = self.results[5]
        compliant.intended = compliant.actual
        compliant.save()
        response = self.client.get(reverse("plugins:nautobot_golden_config_extension_yang:drift_report"))
        self.assertEqual(response.context["totals"], {"compliant": 1, "accepted": 3, "unaccepted": 2})
        self.assertContains(response, "Change ticket 0")

        detail = reverse("plugins:nautobot_golden_config:configcompliance", kwargs={"pk": self.results[4].pk})
        self.assertNotContains(self.client.get(detail), "Accept Drift")
        self.add_permissions("nautobot_golden_config_extension_yang.add_driftacceptance")
        self.assertContains(self.client.get(detail), "Accept Drift")
        self.assertTrue(ConfigCompliance.objects.filter(pk=self.results[4].pk, compliance=False).exists())

    def test_query_count_does_not_grow_with_acceptances(self):
        self.add_permissions(
            "nautobot_golden_config.view_configcompliance", "nautobot_golden_config_extension_yang.view_driftacceptance"
        )
        url = reverse("plugins:nautobot_golden_config_extension_yang:drift_report")
        # The first request also loads the session and permission caches.
        self.client.get(url)
        with CaptureQueriesContext(connection) as before:
            self.client.get(url)
        for result in self.results[3:]:
            models.DriftAcceptance.objects.create(
                config_compliance=result, accepted_by=self.user, reason="More", expires=_future()
            )
        with CaptureQueriesContext(connection) as after:
            response = self.client.get(url)
        self.assertEqual(response.context["totals"]["accepted"], 6)
        self.assertEqual(len(after), len(before))

    def test_acceptances_follow_object_permissions(self):
        self.add_permissions("nautobot_golden_config.view_configcompliance")
        permission = ObjectPermission.objects.create(
            name="Ticket 0 only", actions=["view"], constraints={"reason": "Change ticket 0"}
        )
        permission.object_types.add(ContentType.objects.get_for_model(models.DriftAcceptance))
        permission.users.add(self.user)
        response = self.client.get(reverse("plugins:nautobot_golden_config_extension_yang:drift_report"))
        self.assertEqual(response.context["totals"]["accepted"], 1)
        self.assertContains(response, "Change ticket 0")
        self.assertNotContains(response, "Change ticket 1")
