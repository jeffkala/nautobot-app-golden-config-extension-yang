"""Jobs for nautobot_golden_config_extension_yang."""

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from nautobot.apps.jobs import BooleanVar, DryRunVar, FileVar, Job, MultiObjectVar, ObjectVar, StringVar, register_jobs
from nautobot.dcim.models import Device, Platform, SoftwareVersion
from nautobot.extras.choices import ApprovalWorkflowStateChoices
from nautobot.extras.models import ApprovalWorkflow, ScheduledJob
from nautobot_golden_config.models import ComplianceFeature, GoldenConfigSetting
from yang_adapters.benchmark import CONFIG, parse_xccdf

from nautobot_golden_config_extension_yang.benchmarks import draft_catalog
from nautobot_golden_config_extension_yang.catalog import catalog_entries
from nautobot_golden_config_extension_yang.compiled import using_schema
from nautobot_golden_config_extension_yang.discovery import SchemaDiscovery, representative_devices
from nautobot_golden_config_extension_yang.models import SchemaBinding
from nautobot_golden_config_extension_yang.packs import import_control_pack
from nautobot_golden_config_extension_yang.preflight import check_documents, intended_documents
from nautobot_golden_config_extension_yang.remediation import digest, plan_device, push
from nautobot_golden_config_extension_yang.rules import YangSetupError, bound_schema_set, default_protocol
from nautobot_golden_config_extension_yang.verification import probe_schema_set

name = "Golden Config – YANG"  # pylint: disable=invalid-name


class DiscoverSchemas(Job):
    """Discover the YANG modules devices advertise and bind them to their software versions."""

    devices = MultiObjectVar(model=Device, required=False, description="Devices to discover.")
    software_versions = MultiObjectVar(
        model=SoftwareVersion, required=False, description="Discover one device of each of these versions."
    )
    force = BooleanVar(default=False, description="Re-fetch and recompile even when the module set is already stored.")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Discover YANG Schemas"
        description = (
            "Read each software version's YANG module set over NETCONF and gNMI from one representative device, "
            "compile the control catalog's modules, and bind the result to the version. Read-only toward devices."
        )
        has_sensitive_variables = False

    def run(self, *, devices=None, software_versions=None, force=False):  # pylint: disable=arguments-differ
        """Discover a representative device per selected software version."""
        if not devices and not software_versions:
            self.fail("Select devices or software versions.")
            return
        selected = Device.objects.restrict(self.user, "view").filter(
            Q(pk__in=[device.pk for device in devices or []]) | Q(software_version__in=list(software_versions or []))
        )
        representatives = representative_devices(selected)
        if not representatives:
            self.fail("No selected device has a software version, a primary IP and a platform network driver.")
            return
        discovery = SchemaDiscovery(self.logger, force=force)
        failed = []
        for device in representatives:
            self.logger.info("Discovering %s (%s).", device, device.software_version, extra={"object": device})
            outcomes = discovery.run(device)
            if not any(outcome.schema_set for outcome in outcomes):
                failed.append(device)
        if failed:
            self.fail(f"No protocol worked for {', '.join(str(device) for device in failed)}.")


class VerifyTrackedPaths(Job):
    """Read each tracked path from a device and record whether it holds data."""

    software_versions = MultiObjectVar(model=SoftwareVersion, description="Verify these versions' tracked paths.")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Verify YANG Tracked Paths"
        description = (
            "For each software version, read every tracked path over each bound protocol from one representative "
            "device and mark it verified, empty or error. Read-only toward devices."
        )
        has_sensitive_variables = False

    def run(self, *, software_versions):  # pylint: disable=arguments-differ
        """Probe one representative device per software version."""
        devices = Device.objects.restrict(self.user, "view").filter(software_version__in=list(software_versions))
        representatives = representative_devices(devices)
        if not representatives:
            self.fail("No device of these versions has a primary IP and a platform network driver.")
            return
        for device in representatives:
            bindings = SchemaBinding.objects.filter(software_version=device.software_version).filter(
                Q(device_type__isnull=True) | Q(device_type=device.device_type)
            )
            for binding in bindings.select_related("schema_set"):
                results = probe_schema_set(binding.schema_set, device)
                self.logger.info(
                    "%s on %s: %s.",
                    binding.schema_set,
                    device,
                    ", ".join(f"{count} {status}" for status, count in sorted(results.items())) or "no tracked paths",
                    extra={"object": binding.schema_set},
                )


class PreflightIntended(Job):
    """Validate devices' Golden Config intended YANG documents against their release or a target release."""

    devices = MultiObjectVar(model=Device, description="Devices whose intended YANG documents to validate.")
    target_software_version = ObjectVar(
        model=SoftwareVersion,
        required=False,
        description="Release to validate against before an upgrade (MH-7). Empty validates against each "
        "device's own release.",
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Validate YANG Intended Data"
        description = (
            "Validate each device's intended YANG documents, as Golden Config's intended job wrote them, against "
            "the schema set of its release or of a target release (pre-flight). Errors are reported in plain "
            "language. No device access."
        )
        has_sensitive_variables = False

    def run(self, *, devices, target_software_version=None):  # pylint: disable=arguments-differ
        """Validate every device's documents; fail if any is invalid."""
        devices = (
            Device.objects.restrict(self.user, "view")
            .filter(pk__in=[device.pk for device in devices])
            .select_related("platform", "software_version", "device_type")
            .order_by("name")
        )
        invalid = 0
        for device in devices:
            invalid += self._check_device(device, target_software_version)
        if invalid:
            self.fail(f"{invalid} intended document(s) are not valid.")

    def _check_device(self, device, target) -> int:
        """Validate one device's documents; return how many are invalid."""
        settings = GoldenConfigSetting.objects.get_for_device(device)
        if settings is None or settings.intended_repository is None:
            self.logger.warning("No Golden Config setting with an intended repository.", extra={"object": device})
            return 0
        version_device = device
        if target is not None:
            version_device = Device(platform=device.platform, software_version=target, device_type=device.device_type)
        try:
            protocol = default_protocol(device.platform)
            schema_set = bound_schema_set(version_device, protocol)
        except YangSetupError as error:
            self.logger.error("%s", error, extra={"object": device})
            return 1
        documents = intended_documents(device, settings, self.logger)
        if not documents:
            self.logger.info("The platform has no YANG rules.", extra={"object": device})
            return 0
        with using_schema(schema_set) as compiled:
            checks = check_documents(compiled, documents, protocol)
        invalid = 0
        for check in checks:
            if check.missing:
                self.logger.warning(
                    "%s (%s): no intended document; run Generate Intended Configurations.",
                    check.feature,
                    check.rule_path,
                    extra={"object": device},
                )
            for error in check.errors:
                self.logger.error("%s (%s): %s", check.feature, check.rule_path, error, extra={"object": device})
            invalid += bool(check.errors)
        self.logger.info(
            "Validated %s document(s) against %s: %s invalid.",
            sum(not check.missing for check in checks),
            schema_set,
            invalid,
            extra={"object": device},
        )
        return invalid


class ImportControlPack(Job):
    """Create Golden Config features and YANG rules for every mapped catalog control of a platform."""

    platform = ObjectVar(model=Platform, description="Platform to create the rules for.")
    overwrite = BooleanVar(
        default=False, description="Point existing YANG rules of the pack's features at the pack's paths."
    )

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Import YANG Control Pack"
        description = (
            "Create a Golden Config feature and YANG rule, with its YANG settings, for each control the catalog "
            "maps for the platform's network driver. Controls that do not apply or need CLI are listed. The "
            "pack's Jinja snippets are in the app's `catalog/snippets/` folder. No device access."
        )
        has_sensitive_variables = False

    def run(self, *, platform, overwrite=False):  # pylint: disable=arguments-differ
        """Import the pack and log each control's outcome."""
        if not catalog_entries(platform.network_driver):
            self.fail(f"The control catalog maps no controls for network driver `{platform.network_driver}`.")
            return
        result = import_control_pack(platform, overwrite=overwrite)
        for label, controls in (("Created", result.created), ("Updated", result.updated)):
            for control in controls:
                self.logger.info("%s the rule for `%s`.", label, control, extra={"object": platform})
        for control, reason in result.skipped.items():
            self.logger.warning("Skipped `%s`: %s.", control, reason, extra={"object": platform})
        for control, reason in result.not_enforced.items():
            self.logger.info("`%s` is not enforced through YANG: %s", control, reason, extra={"object": platform})
        self.logger.info(
            "%s created, %s updated, %s unchanged, %s skipped.",
            len(result.created),
            len(result.updated),
            len(result.unchanged),
            len(result.skipped),
            extra={"object": platform},
        )


class ImportBenchmark(Job):
    """Read a STIG XCCDF benchmark into a draft control catalog to map on the lab and review."""

    benchmark = FileVar(description="DISA STIG XCCDF file (the `*-xccdf.xml` inside the STIG zip).")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Import Benchmark (STIG XCCDF)"
        description = (
            "Read each rule's id, title, severity, check and fix, suggest whether it is configuration, operational "
            "state or manual, and attach a draft control catalog to the job result for lab mapping and review. "
            "No device access; nothing is created in Nautobot."
        )
        has_sensitive_variables = False

    def run(self, *, benchmark):  # pylint: disable=arguments-differ
        """Parse the file and attach the draft catalog."""
        try:
            rules = parse_xccdf(benchmark.read())
        except ValueError as error:
            self.fail(f"`{benchmark.name}` is not a readable XCCDF benchmark: {error}")
            return
        if not rules:
            self.fail(f"`{benchmark.name}` has no rules.")
            return
        for rule in rules:
            self.logger.info("`%s` (%s): %s – %s.", rule.stig_id, rule.severity, rule.classification, rule.title)
        configuration = sum(rule.classification == CONFIG for rule in rules)
        self.create_file("draft_controls.yml", draft_catalog(rules, benchmark.name))
        self.logger.info(
            "%s rules: %s configuration, %s operational state or manual. Download `draft_controls.yml` below.",
            len(rules),
            configuration,
            len(rules) - configuration,
        )


def run_is_approved(job_result) -> bool:
    """Whether the run comes from a scheduled job whose approval workflow was approved."""
    scheduled = job_result.scheduled_job
    if scheduled is None:
        return False
    return ApprovalWorkflow.objects.filter(
        object_under_review_content_type=ContentType.objects.get_for_model(ScheduledJob),
        object_under_review_object_id=scheduled.pk,
        current_state=ApprovalWorkflowStateChoices.APPROVED,
    ).exists()


class RemediateYangDrift(Job):
    """Push intended data for non-compliant YANG rules, after a dry run and an approval."""

    devices = MultiObjectVar(model=Device, description="Devices to remediate.")
    features = MultiObjectVar(
        model=ComplianceFeature,
        required=False,
        description="Only these features; all non-compliant YANG features if empty.",
    )
    payload_digest = StringVar(
        required=False,
        description="The digest the dry run printed. Required to push, so the push applies exactly what was reviewed.",
    )
    dryrun = DryRunVar(description="Show the payloads without changing devices.")

    class Meta:  # pylint: disable=too-few-public-methods
        """Job metadata."""

        name = "Remediate YANG Drift"
        description = (
            "Make the configuration of each non-compliant Golden Config YANG rule match its intended data: one gNMI "
            "Set, or one NETCONF confirmed commit, per protocol. A dry run shows the payloads and their digest; a "
            "push needs that digest and an approved run (an approval workflow on Scheduled Jobs for this job)."
        )
        # Stays False because approval workflows reject jobs that set it; this job has no sensitive variables.
        has_sensitive_variables = False

    def run(self, *, devices, features=None, payload_digest="", dryrun=True):  # pylint: disable=arguments-differ
        """Plan every device; on a dry run show the payloads, otherwise check approval and digest, then push."""
        features = features if features is not None and features.exists() else None
        permitted = Device.objects.restrict(self.user, "change").filter(pk__in=[device.pk for device in devices])
        for device in devices.exclude(pk__in=permitted.values_list("pk", flat=True)):
            self.logger.warning(
                "Not remediating: you do not have permission to change this device.", extra={"object": device}
            )
        plans = [plan_device(device, features) for device in permitted.order_by("name")]
        for plan in plans:
            for feature, reason in plan.skipped.items():
                self.logger.warning("Not remediating `%s`: %s.", feature, reason, extra={"object": plan.device})
            if plan.transactions:
                self.logger.info("Payloads:\n```\n%s\n```", plan.payloads, extra={"object": plan.device})
        planned = [plan for plan in plans if plan.transactions]
        if not planned:
            self.logger.info("Nothing to remediate: no non-compliant YANG rule with a usable payload.")
            return
        fingerprint = digest(plans)
        self.create_file(
            "remediation_payloads.txt",
            "\n\n".join(f"## {plan.device.name}\n{plan.payloads}" for plan in planned),
        )
        if dryrun:
            self.logger.info(
                "Payload digest: `%s`. To push these payloads, run the job again with dry run off and this digest; "
                "the run waits for approval.",
                fingerprint,
            )
            return
        if not run_is_approved(self.job_result):
            self.fail(
                "Pushing needs an approved run. Add an approval workflow definition for Scheduled Jobs with the "
                'constraint `{"job_model__job_class_name": "RemediateYangDrift"}`, then run the job again.'
            )
            return
        if payload_digest.strip() != fingerprint:
            self.fail(
                f"The payloads changed since the dry run (digest `{fingerprint}`, approved `{payload_digest}`). "
                "Run a new dry run and get it approved."
            )
            return
        self._push(planned)

    def _push(self, plans):
        failed = False
        for plan in plans:
            try:
                results = push(plan)
            # Transport and device errors come from several libraries; each is reported and the device left as is.
            except Exception as error:  # pylint: disable=broad-exception-caught
                failed = True
                self.logger.error(
                    "Push failed, and the failed transaction was not applied: %s", error, extra={"object": plan.device}
                )
                continue
            for transaction, result in zip(plan.transactions, results, strict=True):
                self.logger.info(
                    "Applied %s over %s. %s",
                    ", ".join(transaction.features),
                    transaction.protocol,
                    result.detail,
                    extra={"object": plan.device},
                )
        if failed:
            self.fail("At least one device was not remediated; see the log.")
        else:
            self.logger.info("Done. Run Golden Config backup and compliance to confirm the results.")


jobs = [DiscoverSchemas, VerifyTrackedPaths, PreflightIntended, ImportControlPack, ImportBenchmark, RemediateYangDrift]
register_jobs(*jobs)
