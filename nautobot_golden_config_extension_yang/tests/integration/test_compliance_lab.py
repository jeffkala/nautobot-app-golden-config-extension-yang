"""YANG compliance and remediation against the SR Linux lab.

Each step uses what Golden Config's jobs call: the backup document comes from the dispatcher's collector, the
intended document from the pack's template in Golden Config's Jinja environment, and saving a `ConfigCompliance`
runs this app's `get_custom_compliance` and `get_custom_remediation`. Plans are deployed with the code the
dispatcher's `merge_config` runs. Only srl2 is changed, always under a checkpoint.
"""

import unittest

import yaml
from django.contrib.auth import get_user_model
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import ConfigContext, Job
from nautobot_golden_config.models import ComplianceRule, ConfigCompliance

from nautobot_golden_config_extension_yang import choices, remediation
from nautobot_golden_config_extension_yang.backup import collect_documents
from nautobot_golden_config_extension_yang.rules import APP_CONTEXT_KEY, rule_paths
from nautobot_golden_config_extension_yang.tests.integration.lab import (
    LAB_DIR,
    LAB_ENABLED,
    SKIP_REASON,
    Srl2,
    create_lab,
    create_pack,
    render_intended,
)

# Changes that hold masked secrets are never deployed, and these refer to what those configure (NTP keys, the
# TACACS server group), so SR Linux rejects them in a transaction without it.
LEAFREF_DEPENDENTS = ("ntp-servers", "aaa-login")


@unittest.skipUnless(LAB_ENABLED, SKIP_REASON)
class ComplianceLabTest(TransactionTestCase):
    """Compliance has no false positives on a hardened node, detects drift, and deploying a plan fixes it."""

    def setUp(self):
        super().setUp()
        self.platform, versions, self.devices = create_lab()
        create_pack(self.platform)
        get_user_model().objects.create_superuser(username="test-user")
        job = Job.objects.get(job_class_name="DiscoverSchemas")
        job.enabled = True
        job.save()
        result = run_job_for_testing(job, job_kwargs={"software_versions": [v.pk for v in versions.values()]})
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.intended = render_intended(self.platform, yaml.safe_load((LAB_DIR / "config_context.yml").read_text()))
        self.protocol = ConfigContext.objects.create(name="YANG Lab Protocol", data={})
        self.protocol.locations.add(self.devices["srl2"].location)

    def refresh(self, device) -> dict[str, ConfigCompliance]:
        """Back up `device` and store a result per rule, selecting each rule's paths as Golden Config does."""
        documents, _unsupported = collect_documents(device)
        results = {}
        for rule in ComplianceRule.objects.filter(platform=self.platform).select_related("feature"):
            paths = rule_paths(rule)
            results[rule.feature.slug], _ = ConfigCompliance.objects.update_or_create(
                device=device,
                rule=rule,
                defaults={
                    "actual": {path: documents[path] for path in paths if path in documents},
                    "intended": {path: self.intended[path] for path in paths if path in self.intended},
                },
            )
        return results

    def compliance(self, device) -> dict[str, bool]:
        """`{feature: compliant}` after a fresh refresh."""
        return {feature: result.compliance for feature, result in self.refresh(device).items()}

    def assertCompliant(self, results: dict[str, ConfigCompliance], features):  # pylint: disable=invalid-name
        """Every one of `features` is compliant; the message shows the differences of those that are not."""
        failing = {
            feature: {"missing": results[feature].missing, "extra": results[feature].extra}
            for feature in features
            if not results[feature].compliance
        }
        self.assertEqual(failing, {})

    def deploy(self, device, results: dict[str, ConfigCompliance], excluded=()) -> set[str]:
        """Deploy the remediation of every non-compliant feature but `excluded`; returns the features with changes.

        Features that hold secrets have only `# Not remediated` comments, so nothing is deployed for them.
        """
        changes = {
            feature: remediation.parse_plan(result.remediation or "")
            for feature, result in results.items()
            if not result.compliance and feature not in excluded
        }
        features = {feature for feature, feature_changes in changes.items() if feature_changes}
        remediation.push(device, [change for feature in sorted(features) for change in changes[feature]])
        return features

    def test_drift_deploy_and_zero_false_positives_on_srl2(self):
        srl2, node = self.devices["srl2"], Srl2()
        node.save_checkpoint()
        try:
            for protocol in (choices.ProtocolChoices.GNMI, choices.ProtocolChoices.NETCONF):
                with self.subTest(protocol=protocol):
                    self.protocol.data = {APP_CONTEXT_KEY: {"protocol": protocol}}
                    self.protocol.validated_save()
                    node.revert()
                    drifted = self.refresh(srl2)
                    self.assertFalse(drifted["login-banner"].compliance)
                    deployed = self.deploy(srl2, drifted, excluded=LEAFREF_DEPENDENTS)
                    self.assertIn("login-banner", deployed)
                    self.assertCompliant(self.refresh(srl2), deployed)

                    # A transaction the device rejects (a leafref to a change never deployed) changes nothing.
                    node.revert()
                    before = self.refresh(srl2)
                    with self.assertRaises(Exception):  # noqa: B017 -- gNMI and NETCONF raise their own errors
                        self.deploy(srl2, before)
                    self.assertEqual(self.compliance(srl2), {key: value.compliance for key, value in before.items()})

            node.revert()
            node.apply_baseline()
            hardened = self.refresh(srl2)
            self.assertCompliant(hardened, hardened)
        finally:
            node.revert(clear=True)

    def test_previous_release_reports_unsupported_intent_readably(self):
        results = self.refresh(self.devices["srl1"])
        # 25.10.5 has no OpenConfig NTP authentication: the messages name the release and the leaf.
        for feature, message in (
            ("ntp-authentication", "is not in the YANG schema of"),
            ("ntp-servers", "`key-id` is not part of"),
        ):
            with self.subTest(feature=feature):
                self.assertFalse(results[feature].compliance)
                self.assertIn(message, " ".join(results[feature].missing))
