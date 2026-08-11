from apps.security.views import healthz
from django.urls import include, path
from django.views.decorators.cache import never_cache
from django.views.generic import RedirectView

urlpatterns = [
    path("healthz", never_cache(healthz), name="healthz"),
    path("auth/", include("apps.accounts.urls")),
    path("", RedirectView.as_view(pattern_name="accounts:login", permanent=False)),
]
