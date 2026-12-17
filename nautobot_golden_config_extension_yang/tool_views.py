"""UI tools that are not one model's views: CLI-to-path finder, control coverage, and YANG rule authoring."""

import uuid

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.text import slugify
from nautobot.apps.views import ContentTypePermissionRequiredMixin, GenericView
from nautobot.dcim.models import Platform
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice
from nautobot_golden_config.models import ComplianceFeature, ComplianceRule, ConfigCompliance
from yang_adapters import normalize, paths

from nautobot_golden_config_extension_yang import forms, models
from nautobot_golden_config_extension_yang.catalog import COVERAGE_STATUSES, catalog_drivers, coverage
from nautobot_golden_config_extension_yang.choices import DriftAcceptanceStatusChoices
from nautobot_golden_config_extension_yang.finder import (
    find_paths,
    platform_schema_sets,
    unverified_reason,
)
from nautobot_golden_config_extension_yang.schema_index import schema_index

APP = "nautobot_golden_config_extension_yang"


def _uuid(value: str | None) -> uuid.UUID | None:
    """`value` as a UUID, or None when it is missing or malformed (query strings are user input)."""
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


class CliPathFinderView(ContentTypePermissionRequiredMixin, GenericView):
    """Find native and OpenConfig paths for a CLI line or keywords (MH-4)."""

    template_name = f"{APP}/cli_path_finder.html"

    def get_required_permission(self):
        """Searching reads tracked paths and schema sets."""
        return f"{APP}.view_trackedpath"

    def get(self, request):
        """Show the form and, when submitted, the matches side by side."""
        form = forms.CliPathFinderForm(request.GET or None)
        context = {"form": form, "title": "CLI-to-Path Finder"}
        if form.is_valid():
            platform, text = form.cleaned_data["platform"], form.cleaned_data["q"]
            matches = find_paths(platform, text)
            context.update(
                {
                    "platform": platform,
                    "native": [match for match in matches if match.family == "native"],
                    "openconfig": [match for match in matches if match.family == "openconfig"],
                    "searched": True,
                    "has_schema": bool(platform_schema_sets(platform)),
                }
            )
        return render(request, self.template_name, context)


class PathSearchView(ContentTypePermissionRequiredMixin, GenericView):
    """JSON path suggestions for the rule form's autocomplete (`?platform=<pk>&q=<text>`)."""

    def get_required_permission(self):
        """Suggestions read tracked paths and schema sets."""
        return f"{APP}.view_trackedpath"

    def get(self, request):
        """Return up to 25 ranked suggestions."""
        platform = Platform.objects.restrict(request.user, "view").filter(pk=_uuid(request.GET.get("platform"))).first()
        text = request.GET.get("q", "")
        if platform is None or len(text.strip()) < 2:
            return JsonResponse({"results": []})
        results = [
            {
                "path": match.path,
                "family": match.family,
                "source": match.source,
                "status": match.status or "untracked",
                "control": match.control,
            }
            for match in find_paths(platform, text)
        ]
        return JsonResponse({"results": results})


class ControlCoverageView(ContentTypePermissionRequiredMixin, GenericView):
    """Per platform, how each catalog control is enforced: OpenConfig, native, CLI only, or not applicable."""

    template_name = f"{APP}/control_coverage.html"

    def get_required_permission(self):
        """The report reads YANG rule settings."""
        return f"{APP}.view_yangruleextension"

    def get(self, request):
        """One table per platform whose network driver the catalog covers, or only the chosen platform."""
        form = forms.ControlCoverageForm(request.GET or None)
        platforms = (
            Platform.objects.restrict(request.user, "view")
            .filter(network_driver__in=catalog_drivers())
            .order_by("name")
        )
        if form.is_valid() and form.cleaned_data["platform"]:
            platforms = platforms.filter(pk=form.cleaned_data["platform"].pk)
        reports = []
        for platform in platforms:
            rules = {
                rule.feature.slug: rule
                for rule in ComplianceRule.objects.restrict(request.user, "view")
                .filter(platform=platform)
                .select_related("feature")
            }
            rows = [(row, rules.get(row.control)) for row in coverage(platform.network_driver)]
            counts = {label: sum(1 for row, _ in rows if row.status == key) for key, label in COVERAGE_STATUSES.items()}
            reports.append({"platform": platform, "rows": rows, "counts": counts})
        return render(
            request,
            self.template_name,
            {"form": form, "reports": reports, "statuses": COVERAGE_STATUSES, "title": "Control Coverage"},
        )


class YangRuleCreateView(ContentTypePermissionRequiredMixin, GenericView):
    """Create a Golden Config `yang` rule from a discovered path, without writing YANG or code (SPEC 6.4, MH-2)."""

    template_name = f"{APP}/yang_rule_create.html"
    additional_permissions = ["nautobot_golden_config.add_compliancerule"]

    def get_required_permission(self):
        """Creating a rule creates its YANG settings too."""
        return f"{APP}.add_yangruleextension"

    def get(self, request):
        """Show the form, prefilled from `?platform=` and `?path=` (as the finder links)."""
        form = forms.YangRuleCreateForm(initial=request.GET.dict(), user=request.user)
        return render(request, self.template_name, {"form": form, "title": "Create YANG Rule"})

    def post(self, request):
        """Validate the path against the platform's schema and verification, then create the rule."""
        form = forms.YangRuleCreateForm(request.POST, user=request.user)
        unverified = ""
        if form.is_valid() and form.cleaned_data["new_feature"]:
            if not request.user.has_perm("nautobot_golden_config.add_compliancefeature"):
                form.add_error("new_feature", "You do not have permission to create Golden Config features.")
        if form.is_valid():
            platform = form.cleaned_data["platform"]
            canonical = form.cleaned_data["path"].strip()
            error = _path_error(platform, canonical)
            if error:
                form.add_error("path", error)
            else:
                unverified = unverified_reason(platform, canonical)
                if unverified and not form.cleaned_data["allow_unverified"]:
                    form.add_error("allow_unverified", f"This path is not verified: {unverified}")
        extension = None
        if form.is_valid():
            try:
                extension = _create_rule(form.cleaned_data, request.user)
            except ValidationError as error:
                form.add_error(None, error)
        if extension is None:
            return render(
                request,
                self.template_name,
                {"form": form, "title": "Create YANG Rule", "unverified": unverified},
            )
        messages.success(request, f"Created YANG rule {extension.compliance_rule}.")
        if unverified:
            messages.warning(request, f"The path is not verified: {unverified}")
        return redirect(extension.get_absolute_url())


def _path_error(platform: Platform, canonical: str) -> str:
    """Why `canonical` cannot be a rule path on `platform`, or `""`."""
    try:
        keyless = paths.keyless(canonical)
    except paths.PathError as error:
        return str(error)
    schema_sets = platform_schema_sets(platform)
    if not schema_sets:
        return f"{platform} has no schema set yet. Run Discover YANG Schemas for one of its devices first."
    if not any(keyless in schema_index(schema_set) for schema_set in schema_sets):
        return (
            f"`{keyless}` is not in the schema sets of {platform}. If its module is outside the catalog scope, "
            "create the rule from the Golden Config rule form and re-run discovery to bring the module in."
        )
    return ""


@transaction.atomic
def _create_rule(data: dict, user) -> models.YangRuleExtension:
    """Create the feature (if new), the rule and its extension; rolls back unless `user` may add each one.

    Raises:
        ValidationError: When an object fails validation or falls outside `user`'s object permissions.
    """
    created = []
    feature = data["feature"]
    if feature is None:
        feature = ComplianceFeature(name=data["new_feature"], slug=slugify(data["new_feature"]))
        feature.validated_save()
        created.append(feature)
    canonical = data["path"].strip()
    rule = ComplianceRule(
        feature=feature,
        platform=data["platform"],
        config_type=ComplianceRuleConfigTypeChoice.TYPE_YANG,
        match_config=normalize.canonical_to_restconf(canonical),
        description=data["description"],
        config_ordered=False,
        # Golden Config calls this app's normalized comparison only for rules with custom compliance on.
        custom_compliance=True,
    )
    rule.validated_save()
    extension = models.YangRuleExtension(compliance_rule=rule, canonical_path=canonical)
    extension.validated_save()
    created += [rule, extension]
    # Object permissions can constrain what a user may add (for example to some platforms), as ObjectEditView checks.
    for obj in created:
        if not type(obj).objects.restrict(user, "add").filter(pk=obj.pk).exists():
            raise ValidationError(f"You do not have permission to create {obj._meta.verbose_name} {obj}.")
    return extension


class DriftReportView(ContentTypePermissionRequiredMixin, GenericView):
    """Compliance results split into compliant, accepted drift and unaccepted drift (SH-1)."""

    template_name = f"{APP}/drift_report.html"
    additional_permissions = [f"{APP}.view_driftacceptance"]

    def get_required_permission(self):
        """The report reads Golden Config compliance results."""
        return "nautobot_golden_config.view_configcompliance"

    def get(self, request):
        """Count results per feature and list each non-compliant one with its acceptance, if any."""
        form = forms.ControlCoverageForm(request.GET or None)
        results = ConfigCompliance.objects.restrict(request.user, "view").select_related(
            "device", "rule__feature", "rule__platform"
        )
        if form.is_valid() and form.cleaned_data["platform"]:
            results = results.filter(rule__platform=form.cleaned_data["platform"])
        drift = results.filter(compliance=False)
        acceptances = {}
        for acceptance in (
            models.DriftAcceptance.objects.restrict(request.user, "view")
            .filter(config_compliance__in=drift)
            .select_related("accepted_by")
            .order_by("-expires")
        ):
            acceptances.setdefault(acceptance.config_compliance_id, acceptance)
        rows = []
        totals = {"compliant": results.filter(compliance=True).count(), "accepted": 0, "unaccepted": 0}
        for result in drift.order_by("device__name", "rule__feature__name"):
            acceptance = acceptances.get(result.pk)
            if acceptance is not None:
                # `status` compares with the result; reuse the one already loaded.
                acceptance.config_compliance = result
            accepted = acceptance is not None and acceptance.status == DriftAcceptanceStatusChoices.ACTIVE
            totals["accepted" if accepted else "unaccepted"] += 1
            rows.append({"result": result, "acceptance": acceptance, "accepted": accepted})
        return render(
            request,
            self.template_name,
            {"form": form, "rows": rows, "totals": totals, "title": "YANG Drift Report"},
        )
