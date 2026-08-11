from django.urls import path

from .views import approve_export_view

app_name = "export-approvals"

urlpatterns = [
    path("<uuid:export_id>/approve/", approve_export_view, name="approve"),
]
