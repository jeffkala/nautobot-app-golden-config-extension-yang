"""Django API urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from nautobot.apps.api import OrderedDefaultRouter

from nautobot_golden_config_extension_yang.api import views

router = OrderedDefaultRouter()
router.register("yang-modules", views.YangModuleViewSet)
router.register("schema-sets", views.SchemaSetViewSet)
router.register("schema-members", views.SchemaMemberViewSet)
router.register("schema-bindings", views.SchemaBindingViewSet)
router.register("module-adoptions", views.ModuleAdoptionViewSet)
router.register("tracked-paths", views.TrackedPathViewSet)
router.register("yang-rule-extensions", views.YangRuleExtensionViewSet)
router.register("yang-platform-settings", views.YangPlatformSettingViewSet)
router.register("drift-acceptances", views.DriftAcceptanceViewSet)

app_name = "nautobot_golden_config_extension_yang-api"
urlpatterns = router.urls
