from apps.catalog.api import dataset_list, query_dataset, query_job_detail
from apps.estimates.api import create_estimate
from apps.security.views import healthz
from django.urls import include, path
from django.views.decorators.cache import never_cache

urlpatterns = [
    path("healthz", never_cache(healthz), name="healthz"),
    path("auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.workspace.api.urls")),
    path("api/v1/estimates/", create_estimate, name="estimate-create"),
    path("api/v1/catalog/datasets/", dataset_list, name="catalog-dataset-list"),
    path("api/v1/catalog/query/", query_dataset, name="catalog-query"),
    path("api/v1/catalog/jobs/<uuid:job_id>/", query_job_detail, name="catalog-query-job"),
    path("files/", include("apps.files.urls")),
    path("security-center/", include("apps.security_center.urls")),
    path("data/", include("apps.catalog.urls")),
    path("finance/", include("apps.estimates.urls")),
    path("", include("apps.workspace.urls")),
]
