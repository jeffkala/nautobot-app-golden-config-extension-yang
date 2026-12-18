"""The CLI-to-Path Finder: build a Golden Config YANG rule from CLI lines a user already knows (ADR-0049)."""

from urllib.parse import urlencode

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from nautobot.apps.views import ContentTypePermissionRequiredMixin, GenericView
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice

from nautobot_golden_config_extension_yang import forms
from nautobot_golden_config_extension_yang.choices import PathStatusChoices
from nautobot_golden_config_extension_yang.finder import PathFinder, PathMatch
from nautobot_golden_config_extension_yang.models import YangSchema, module_source_url

APP = "nautobot_golden_config_extension_yang"
ADD_RULE_PERMISSION = "nautobot_golden_config.add_compliancerule"


def rule_form_url(platform, feature, path_list: list[str]) -> str:
    """Return the URL of Golden Config's compliance rule add form, filled in for a YANG rule on `path_list`."""
    query = {
        "platform": platform.pk,
        "config_type": ComplianceRuleConfigTypeChoice.TYPE_JSON,
        "custom_compliance": "True",
        "config_ordered": "False",
        "match_config": "\n".join(path_list),
    }
    if feature is not None:
        query["feature"] = feature.pk
    return f"{reverse('plugins:nautobot_golden_config:compliancerule_add')}?{urlencode(query)}"


def module_link(match: PathMatch, statuses: list[tuple[YangSchema, str]]) -> str | None:
    """Return the URL of the match's module source in the newest schema that has the path, or `None`."""
    yang_schema = next((schema for schema, status in statuses if status != PathStatusChoices.NOT_IN_SCHEMA), None)
    if yang_schema is None or not match.module:
        return None
    return module_source_url(yang_schema.pk, match.module)


class CliPathFinderView(ContentTypePermissionRequiredMixin, GenericView):
    """Find paths for CLI lines, tick the ones a rule should check, and continue to Golden Config's rule form."""

    template_name = f"{APP}/cli_path_finder.html"

    def get_required_permission(self):
        """Searching reads the platform's YANG schemas."""
        return f"{APP}.view_yangschema"

    def get(self, request):
        """Show the form; when submitted, the candidate paths per line, or the rule form when continuing."""
        form = forms.CliPathFinderForm(request.GET or None)
        for field_name in ("platform", "feature"):
            form.fields[field_name].queryset = form.fields[field_name].queryset.restrict(request.user, "view")
        context = {"form": form, "title": "CLI-to-Path Finder"}
        if not form.is_valid():
            return render(request, self.template_name, context)
        platform, feature, lines = (form.cleaned_data[name] for name in ("platform", "feature", "lines"))
        selected = list(dict.fromkeys(request.GET.getlist("path")))
        if request.GET.get("action") == "continue":
            if not request.user.has_perm(ADD_RULE_PERMISSION):
                messages.error(request, "You need permission to add compliance rules.")
            elif feature is None:
                messages.error(request, "Choose the compliance feature the rule belongs to.")
            elif not selected:
                messages.error(request, "Tick at least one path for the rule to check.")
            else:
                return redirect(rule_form_url(platform, feature, selected))
        finder = PathFinder(platform, request.user)
        found = [(line, finder.find(line)) for line in lines]
        listed = list(dict.fromkeys(match.path for _, matches in found for match in matches))
        statuses = finder.version_statuses(listed)
        context.update(
            {
                "platform": platform,
                "schemas": finder.schemas,
                "groups": [
                    {
                        "line": line,
                        "rows": [
                            (
                                match,
                                statuses[match.path],
                                match.path in selected,
                                module_link(match, statuses[match.path]),
                            )
                            for match in matches
                        ],
                    }
                    for line, matches in found
                ],
                # Ticked paths a new search no longer lists stay ticked, so continuing keeps them.
                "kept": [path for path in selected if path not in statuses],
                "searched": True,
            }
        )
        return render(request, self.template_name, context)
