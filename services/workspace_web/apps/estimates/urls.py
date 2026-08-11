from django.urls import path

from .views import owner_estimate_detail

app_name = "estimates"

urlpatterns = [
    path("estimates/<uuid:estimate_id>/", owner_estimate_detail, name="owner-detail"),
]
