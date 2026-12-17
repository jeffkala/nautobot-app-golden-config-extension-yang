"""Django urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView
from nautobot.apps.urls import NautobotUIViewSetRouter

from nautobot_golden_config_extension_yang import tool_views, views

app_name = "nautobot_golden_config_extension_yang"
router = NautobotUIViewSetRouter()
router.register("yang-modules", views.YangModuleUIViewSet)
router.register("schema-sets", views.SchemaSetUIViewSet)
router.register("schema-members", views.SchemaMemberUIViewSet)
router.register("schema-bindings", views.SchemaBindingUIViewSet)
router.register("module-adoptions", views.ModuleAdoptionUIViewSet)
router.register("tracked-paths", views.TrackedPathUIViewSet)
router.register("yang-rule-extensions", views.YangRuleExtensionUIViewSet)
router.register("yang-platform-settings", views.YangPlatformSettingUIViewSet)
router.register("drift-acceptances", views.DriftAcceptanceUIViewSet)

urlpatterns = [
    path(
        "docs/", RedirectView.as_view(url=static("nautobot_golden_config_extension_yang/docs/index.html")), name="docs"
    ),
    path("software-versions/<uuid:pk>/yang/", views.SoftwareVersionYangView.as_view(), name="softwareversion_yang"),
    path(
        "schema-sets/<uuid:pk>/upgrade-impact/",
        views.SchemaSetUpgradeImpactView.as_view(),
        name="schemaset_upgrade_impact",
    ),
    path("module-adoptions/set-status/", views.ModuleAdoptionStatusView.as_view(), name="moduleadoption_set_status"),
    path("tools/cli-path-finder/", tool_views.CliPathFinderView.as_view(), name="cli_path_finder"),
    path("tools/path-search/", tool_views.PathSearchView.as_view(), name="path_search"),
    path("tools/control-coverage/", tool_views.ControlCoverageView.as_view(), name="control_coverage"),
    path("yang-rules/create/", tool_views.YangRuleCreateView.as_view(), name="yang_rule_create"),
    path("tools/drift-report/", tool_views.DriftReportView.as_view(), name="drift_report"),
]

urlpatterns += router.urls
