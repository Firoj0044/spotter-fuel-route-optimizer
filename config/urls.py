from django.urls import include, path
from django.views.generic import RedirectView, TemplateView

urlpatterns = [
    path("", RedirectView.as_view(url="/map/", permanent=False)),
    path("map/", TemplateView.as_view(template_name="fuel_api/map.html"), name="map"),
    path("api/", include("fuel_api.urls")),
]
