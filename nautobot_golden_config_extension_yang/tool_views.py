"""The CLI-to-Path Finder: YANG paths for a CLI line or keywords, linked to Golden Config's rule form."""

from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from nautobot.apps.views import ContentTypePermissionRequiredMixin, GenericView
from nautobot_golden_config.choices import ComplianceRuleConfigTypeChoice

from nautobot_golden_config_extension_yang import forms
from nautobot_golden_config_extension_yang.finder import find_paths, platform_schemas

APP = "nautobot_golden_config_extension_yang"


def rule_form_url(platform, path: str) -> str:
    """Return the URL of Golden Config's compliance rule add form, filled in for a YANG rule on `path`."""
    query = {
        "platform": platform.pk,
        "config_type": ComplianceRuleConfigTypeChoice.TYPE_JSON,
        "custom_compliance": "True",
        "config_ordered": "False",
        "match_config": path,
    }
    return f"{reverse('plugins:nautobot_golden_config:compliancerule_add')}?{urlencode(query)}"


class CliPathFinderView(ContentTypePermissionRequiredMixin, GenericView):
    """Find native and OpenConfig paths for a CLI line or keywords."""

    template_name = f"{APP}/cli_path_finder.html"

    def get_required_permission(self):
        """Searching reads the platform's YANG schemas."""
        return f"{APP}.view_yangschema"

    def get(self, request):
        """Show the form and, when submitted, the matches side by side."""
        form = forms.CliPathFinderForm(request.GET or None)
        form.fields["platform"].queryset = form.fields["platform"].queryset.restrict(request.user, "view")
        context = {"form": form, "title": "CLI-to-Path Finder"}
        if form.is_valid():
            platform, text = form.cleaned_data["platform"], form.cleaned_data["q"]
            rows = [(match, rule_form_url(platform, match.path)) for match in find_paths(platform, text, request.user)]
            context.update(
                {
                    "platform": platform,
                    "native": [row for row in rows if row[0].family == "native"],
                    "openconfig": [row for row in rows if row[0].family == "openconfig"],
                    "searched": True,
                    "has_schema": bool(platform_schemas(platform, request.user)),
                }
            )
        return render(request, self.template_name, context)
