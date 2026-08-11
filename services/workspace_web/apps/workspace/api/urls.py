from django.urls import path

from .views import project_detail, project_list

app_name = "workspace-api"

urlpatterns = [
    path("projects/", project_list, name="project-list"),
    path("projects/<uuid:project_id>/", project_detail, name="project-detail"),
]
