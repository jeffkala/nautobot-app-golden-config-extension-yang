"""Django urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView
from nautobot.apps.urls import NautobotUIViewSetRouter

from nautobot_golden_config_extension_yang import tool_views, views

app_name = "nautobot_golden_config_extension_yang"
router = NautobotUIViewSetRouter()
router.register("yang-modules", views.YangModuleUIViewSet)
router.register("yang-schemas", views.YangSchemaUIViewSet)
router.register("yang-paths", views.YangPathUIViewSet)

urlpatterns = [
    path(
        "docs/", RedirectView.as_view(url=static("nautobot_golden_config_extension_yang/docs/index.html")), name="docs"
    ),
    path("software-versions/<uuid:pk>/yang/", views.SoftwareVersionYangView.as_view(), name="softwareversion_yang"),
    path(
        "yang-schemas/<uuid:pk>/upgrade-impact/",
        views.YangSchemaUpgradeImpactView.as_view(),
        name="yangschema_upgrade_impact",
    ),
    path(
        "yang-schemas/<uuid:pk>/module-source/<str:module>/",
        views.YangSchemaModuleSourceView.as_view(),
        name="yangschema_module_source",
    ),
    path("tools/cli-path-finder/", tool_views.CliPathFinderView.as_view(), name="cli_path_finder"),
]

urlpatterns += router.urls
