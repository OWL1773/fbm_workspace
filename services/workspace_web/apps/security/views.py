from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render

from .health import collect_operational_health


def healthz(request: HttpRequest) -> JsonResponse:
    health = collect_operational_health()
    response = JsonResponse({"status": "ok" if health.ready else "unavailable"})
    response.status_code = 200 if health.ready else 503
    response["Cache-Control"] = "no-store, max-age=0"
    return response


def _generic_error(request: HttpRequest, status: int) -> HttpResponse:
    return render(request, "errors/generic.html", {"status": status}, status=status)


def bad_request(request: HttpRequest, exception: Exception) -> HttpResponse:
    return _generic_error(request, 400)


def permission_denied(request: HttpRequest, exception: Exception) -> HttpResponse:
    return _generic_error(request, 403)


def page_not_found(request: HttpRequest, exception: Exception) -> HttpResponse:
    return _generic_error(request, 404)


def server_error(request: HttpRequest) -> HttpResponse:
    return _generic_error(request, 500)
