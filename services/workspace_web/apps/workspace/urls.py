from django.urls import path

from .views.dashboard import dashboard
from .views.projects import project_detail, project_list
from .views.specifications import specification_detail
from .views.tasks import task_create, task_detail

app_name = "workspace"

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("projects/", project_list, name="project-list"),
    path("projects/<uuid:project_id>/", project_detail, name="project-detail"),
    path("projects/<uuid:project_id>/tasks/new/", task_create, name="task-create"),
    path("tasks/<uuid:task_id>/", task_detail, name="task-detail"),
    path(
        "specifications/<uuid:specification_id>/",
        specification_detail,
        name="specification-detail",
    ),
]
