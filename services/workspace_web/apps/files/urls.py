from django.urls import path

from .views import download_attachment, upload_attachment

app_name = "files"

urlpatterns = [
    path("projects/<uuid:project_id>/attachments/", upload_attachment, name="upload"),
    path("attachments/<uuid:attachment_id>/download/", download_attachment, name="download"),
]
