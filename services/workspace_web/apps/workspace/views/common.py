from django.http import Http404, HttpRequest

from apps.accounts.models import User


def actor_from_request(request: HttpRequest) -> User:
    if not isinstance(request.user, User) or not request.user.is_active:
        raise Http404
    return request.user
