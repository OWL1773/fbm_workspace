from apps.catalog.api import dataset_list, query_dataset, query_job_detail
from apps.estimates.api import create_estimate
from apps.exports.api import create_export, export_status, issue_download_grant
from apps.oauth.internal_api import execute_mcp_tool
from apps.oauth.views import authorization_server_metadata, introspect_view
from apps.security.views import healthz
from django.urls import include, path
from django.views.decorators.cache import never_cache

urlpatterns = [
    path("healthz", never_cache(healthz), name="healthz"),
    path(
        ".well-known/oauth-authorization-server",
        authorization_server_metadata,
        name="oauth-server-metadata",
    ),
    path("internal/v1/oauth/introspect/", introspect_view, name="oauth-introspect"),
    path("internal/v1/mcp/execute/", execute_mcp_tool, name="mcp-internal-execute"),
    path("oauth/", include("apps.oauth.urls")),
    path("auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.workspace.api.urls")),
    path("api/v1/estimates/", create_estimate, name="estimate-create"),
    path("api/v1/catalog/datasets/", dataset_list, name="catalog-dataset-list"),
    path("api/v1/catalog/query/", query_dataset, name="catalog-query"),
    path("api/v1/catalog/jobs/<uuid:job_id>/", query_job_detail, name="catalog-query-job"),
    path("api/v1/exports/", create_export, name="export-create"),
    path("api/v1/exports/<uuid:export_id>/", export_status, name="export-status"),
    path(
        "api/v1/exports/<uuid:export_id>/download-grant/",
        issue_download_grant,
        name="export-download-grant",
    ),
    path("files/", include("apps.files.urls")),
    path("contracts/", include("apps.contracts.urls")),
    path("security-center/", include("apps.security_center.urls")),
    path("data/", include("apps.catalog.urls")),
    path("finance/", include("apps.estimates.urls")),
    path("finance/exports/", include("apps.exports.finance_urls")),
    path("exports/", include("apps.exports.urls")),
    path("", include("apps.workspace.urls")),
]

handler400 = "apps.security.views.bad_request"
handler403 = "apps.security.views.permission_denied"
handler404 = "apps.security.views.page_not_found"
handler500 = "apps.security.views.server_error"
