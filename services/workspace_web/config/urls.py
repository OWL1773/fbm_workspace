from apps.security.views import healthz
from django.urls import include, path
from django.views.decorators.cache import never_cache

urlpatterns = [
    path("healthz", never_cache(healthz), name="healthz"),
    path("auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.workspace.api.urls")),
    path("files/", include("apps.files.urls")),
    path("security-center/", include("apps.security_center.urls")),
    path("", include("apps.workspace.urls")),
]
