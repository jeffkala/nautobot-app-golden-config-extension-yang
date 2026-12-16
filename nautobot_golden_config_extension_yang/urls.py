"""Django urlpatterns declaration for nautobot_golden_config_extension_yang app."""

from django.templatetags.static import static
from django.urls import path
from django.views.generic import RedirectView
from nautobot.apps.urls import NautobotUIViewSetRouter

# Uncomment the following line if you have views to import
# from nautobot_golden_config_extension_yang import views


app_name = "nautobot_golden_config_extension_yang"
router = NautobotUIViewSetRouter()

# Here is an example of how to register a viewset, you will want to replace views.GoldenConfigExtensionYangUIViewSet with your viewset
# router.register("nautobot_golden_config_extension_yang", views.GoldenConfigExtensionYangUIViewSet)


urlpatterns = [
    path(
        "docs/", RedirectView.as_view(url=static("nautobot_golden_config_extension_yang/docs/index.html")), name="docs"
    ),
]

urlpatterns += router.urls
