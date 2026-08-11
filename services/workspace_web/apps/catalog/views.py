from __future__ import annotations

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts.models import User

from .models import Dataset
from .permissions import can_use_dataset


@never_cache
@require_GET
def catalog_index(request: HttpRequest) -> HttpResponse:
    if not isinstance(request.user, User) or not request.user.is_active:
        raise Http404
    datasets = [
        dataset
        for dataset in Dataset.objects.select_related("source").filter(
            is_enabled=True, source__is_enabled=True
        )
        if can_use_dataset(request.user, dataset, "dataset.metadata")
    ]
    return render(request, "catalog/index.html", {"datasets": datasets})
