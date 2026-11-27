from django.urls import include, path
from django.views.generic import RedirectView, TemplateView

from fuel_api.views import TileProxyView

urlpatterns = [
    path("", RedirectView.as_view(url="/map/", permanent=False)),
    path("map/", TemplateView.as_view(template_name="fuel_api/map.html"), name="map"),
    path("api/", include("fuel_api.urls")),
    path("tiles/<int:z>/<int:x>/<int:y>.png", TileProxyView.as_view(), name="tile-proxy"),
]
