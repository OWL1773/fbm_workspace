from django.urls import path

from .views import security_center

app_name = "security-center"

urlpatterns = [path("", security_center, name="index")]
