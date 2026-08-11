from django.urls import path

from .views import (
    authorize_view,
    connections_view,
    create_personal_token_view,
    register_view,
    revoke_connection_view,
    revoke_view,
    token_view,
)

app_name = "oauth"

urlpatterns = [
    path("authorize", authorize_view, name="authorize"),
    path("token", token_view, name="token"),
    path("register", register_view, name="register"),
    path("revoke", revoke_view, name="revoke"),
    path("connections/", connections_view, name="connections"),
    path("connections/create/", create_personal_token_view, name="personal-token-create"),
    path("connections/<uuid:token_id>/revoke/", revoke_connection_view, name="connection-revoke"),
]
