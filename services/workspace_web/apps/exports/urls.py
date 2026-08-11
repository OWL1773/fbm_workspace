from django.urls import path

from .views import download_export

app_name = "exports"

urlpatterns = [path("download/", download_export, name="download")]
