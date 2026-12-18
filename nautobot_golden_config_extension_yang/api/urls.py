"""Django API urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from nautobot.apps.api import OrderedDefaultRouter

from nautobot_golden_config_extension_yang.api import views

router = OrderedDefaultRouter()
router.register("yang-modules", views.YangModuleViewSet)
router.register("yang-schemas", views.YangSchemaViewSet)
router.register("yang-paths", views.YangPathViewSet)

app_name = "nautobot_golden_config_extension_yang-api"
urlpatterns = router.urls
