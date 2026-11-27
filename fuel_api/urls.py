from django.urls import path

from fuel_api.views import RouteApiView

urlpatterns = [path("route/", RouteApiView.as_view(), name="route-api")]
