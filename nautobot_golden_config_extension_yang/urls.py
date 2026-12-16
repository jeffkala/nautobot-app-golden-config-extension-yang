"""Django urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView
from nautobot.apps.urls import NautobotUIViewSetRouter

from nautobot_golden_config_extension_yang import views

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
]

urlpatterns += router.urls
