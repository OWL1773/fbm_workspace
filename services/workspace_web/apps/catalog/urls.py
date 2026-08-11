from django.urls import path

from .views import catalog_index

app_name = "catalog"

urlpatterns = [path("", catalog_index, name="index")]
