from django.urls import path

from .views import contract_detail, contract_index

app_name = "contracts"

urlpatterns = [
    path("", contract_index, name="index"),
    path("<uuid:contract_id>/", contract_detail, name="detail"),
]

