"""YANG compliance and remediation against the SR Linux lab (SPEC Phases 2 and 3).

Intended documents render through Golden Config's own `render_yang_intended` and Jinja environment, actual
documents come from this app's backup path, and results are stored as Golden Config `ConfigCompliance` records,
whose save calls this app's `get_custom_compliance`. Only srl2 is changed, always under a checkpoint.
"""

import unittest

import yaml
from django.contrib.auth import get_user_model
from nautobot.apps.testing import TransactionTestCase, run_job_for_testing
from nautobot.extras.choices import JobResultStatusChoices
from nautobot.extras.models import Job
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, ConfigCompliance
from nautobot_golden_config.utilities.helper import get_django_env
from nautobot_golden_config.utilities.yang import parse_yang_path, render_yang_intended

from nautobot_golden_config_extension_yang import choices, models, remediation
from nautobot_golden_config_extension_yang.backup import collect_yang_config
from nautobot_golden_config_extension_yang.catalog import SNIPPETS_DIR
from nautobot_golden_config_extension_yang.packs import import_control_pack
from nautobot_golden_config_extension_yang.tests.integration.lab import (
    LAB_DIR,
    LAB_ENABLED,
    SKIP_REASON,
    Srl2,
    create_lab,
)

NATIVE_NTP = "/restconf/data/srl_nokia-system:system/srl_nokia-ntp:ntp"
# Rules that hold masked secrets are never remediated, and these refer to what those rules configure (NTP keys,
# the TACACS server group), so SR Linux rejects them in a transaction without it.
LEAFREF_DEPENDENTS = ("ntp-servers", "aaa-login")


@unittest.skipUnless(LAB_ENABLED, SKIP_REASON)
class ComplianceLabTest(TransactionTestCase):
    """Compliance has no false positives on a hardened node, detects drift, and remediation fixes it."""

    def setUp(self):
        super().setUp()
        self.platform, versions, self.devices = create_lab()
        get_user_model().objects.create_superuser(username="test-user")
        import_control_pack(self.platform)
        ComplianceRule.objects.create(
            feature=ComplianceFeature.objects.create(name="ntp-native", slug="ntp-native"),
            platform=self.platform,
            config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG,
            match_config=NATIVE_NTP,
            config_ordered=False,
            custom_compliance=True,
        )
        job = Job.objects.get(job_class_name="DiscoverSchemas")
        job.enabled = True
        job.save()
        result = run_job_for_testing(job, job_kwargs={"software_versions": [v.pk for v in versions.values()]})
        self.assertEqual(result.status, JobResultStatusChoices.STATUS_SUCCESS, result.traceback)
        self.baseline = yaml.safe_load((LAB_DIR / "config_context.yml").read_text())

    def refresh(self, device) -> dict[str, ConfigCompliance]:
        """Render, back up and compare every YANG rule of the platform, as Golden Config's jobs would."""
        rules = ComplianceRule.objects.filter(
            platform=self.platform, config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG
        )
        backup = collect_yang_config(device, [rule.match_config for rule in rules])
        results = {}
        for rule in rules.select_related("feature"):
            if rule.match_config not in backup["config"]:
                continue  # Golden Config creates no result for a rule without a backup (E3045).
            intended = render_yang_intended(
                yang_path=parse_yang_path(rule.match_config),
                jinja_root=str(SNIPPETS_DIR),
                rendered_jinja_template="nokia_srl",
                jinja_env=get_django_env(),
                context={"config_context": self.baseline},
            )
            results[rule.feature.name], _ = ConfigCompliance.objects.update_or_create(
                device=device,
                rule=rule,
                defaults={"intended": intended, "actual": backup["config"].get(rule.match_config)},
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

    def push(self, device, excluded=()) -> remediation.DevicePlan:
        """Remediate every non-compliant feature but `excluded` on `device`."""
        plan = remediation.plan_device(device, ComplianceFeature.objects.exclude(name__in=excluded))
        remediation.push(plan)
        return plan

    def test_drift_remediation_and_zero_false_positives_on_srl2(self):
        srl2, node = self.devices["srl2"], Srl2()
        node.save_checkpoint()
        try:
            drifted = self.compliance(srl2)
            # Drift is found on native and OpenConfig paths for the same intent.
            self.assertFalse(drifted["ntp-native"])
            self.assertFalse(drifted["ntp-servers"])

            for protocol in (choices.ProtocolChoices.GNMI, choices.ProtocolChoices.NETCONF):
                with self.subTest(protocol=protocol):
                    models.YangPlatformSetting.objects.filter(platform=self.platform).update(
                        default_protocol=protocol, overridden=True
                    )
                    node.revert()
                    self.refresh(srl2)
                    plan = self.push(srl2, excluded=LEAFREF_DEPENDENTS)
                    pushed = {feature for transaction in plan.transactions for feature in transaction.features}
                    self.assertIn("login-banner", pushed)
                    self.assertCompliant(self.refresh(srl2), pushed)

                    # A transaction the device rejects (a leafref to a skipped rule) changes nothing.
                    node.revert()
                    before = self.compliance(srl2)
                    with self.assertRaises(Exception):  # noqa: B017 -- gNMI and NETCONF raise their own errors
                        self.push(srl2)
                    self.assertEqual(self.compliance(srl2), before)

            node.revert()
            node.apply_baseline()
            hardened = self.refresh(srl2)
            self.assertCompliant(hardened, hardened)
        finally:
            node.revert(clear=True)

    def test_previous_release_reports_unsupported_intent_readably(self):
        results = self.refresh(self.devices["srl1"])
        # 25.10.5 has no NTP authentication in either model; the message names the leaf, not a libyang error.
        for feature, leaf in (("ntp-servers", "key-id"), ("ntp-native", "ntp-key")):
            with self.subTest(feature=feature):
                self.assertFalse(results[feature].compliance)
                self.assertEqual(results[feature].missing[0], "Intended data is not valid:")
                self.assertIn(f"`{leaf}` is not part of", results[feature].missing[1])
                self.assertIn("software version", results[feature].missing[1])
