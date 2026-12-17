"""Content added to core Nautobot pages."""

from urllib.parse import urlencode

from django.urls import reverse
from django.utils.html import format_html
from nautobot.apps.ui import DistinctViewTab, TemplateExtension


class SoftwareVersionYangTab(TemplateExtension):  # pylint: disable=abstract-method
    """A YANG tab on the Software Version detail page."""

    model = "dcim.softwareversion"
    object_detail_tabs = [
        DistinctViewTab(
            weight=1000,
            tab_id="yang",
            label="YANG",
            url_name="plugins:nautobot_golden_config_extension_yang:softwareversion_yang",
        ),
    ]


class ConfigComplianceAcceptDrift(TemplateExtension):  # pylint: disable=abstract-method
    """An "Accept Drift" button on non-compliant Golden Config compliance results (SH-1)."""

    model = "nautobot_golden_config.configcompliance"

    def buttons(self):
        """The button, for non-compliant results and users who may accept drift."""
        result = self.context["object"]
        user = self.context["request"].user
        if result.compliance or not user.has_perm("nautobot_golden_config_extension_yang.add_driftacceptance"):
            return ""
        url = reverse("plugins:nautobot_golden_config_extension_yang:driftacceptance_add")
        query = urlencode({"config_compliance": result.pk, "return_url": self.context["request"].path})
        return format_html(
            '<a href="{}?{}" class="btn btn-warning">'
            '<span class="mdi mdi-shield-check-outline" aria-hidden="true"></span> Accept Drift</a>',
            url,
            query,
        )


template_extensions = [SoftwareVersionYangTab, ConfigComplianceAcceptDrift]
