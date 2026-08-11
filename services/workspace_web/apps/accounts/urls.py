from django.urls import path

from .views import accept_invitation_view, complete_mfa_view, login_view, logout_view, step_up_view

app_name = "accounts"

urlpatterns = [
    path("invitations/accept/", accept_invitation_view, name="invitation-accept"),
    path("login/", login_view, name="login"),
    path("mfa/complete/", complete_mfa_view, name="mfa-complete"),
    path("step-up/", step_up_view, name="step-up"),
    path("logout/", logout_view, name="logout"),
]
