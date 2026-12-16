"""Content added to core Nautobot pages."""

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


template_extensions = [SoftwareVersionYangTab]
