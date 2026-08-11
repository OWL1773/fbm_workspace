from __future__ import annotations

from datetime import date
from uuid import UUID

from django.core.exceptions import PermissionDenied
from rest_framework import serializers, status
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from apps.accounts.models import User

from .finance_client import FinanceRateLimited, FinanceUnavailable
from .models import Estimate
from .services import request_team_estimate


class EstimateRequestSerializer(serializers.Serializer[dict[str, object]]):
    product_id = serializers.UUIDField()
    period = serializers.DateField()

    def validate_period(self, value: date) -> date:
        if value.day != 1:
            raise serializers.ValidationError("period must identify a calendar month")
        return value


class SafeEstimateSerializer(serializers.ModelSerializer[Estimate]):
    class Meta:
        model = Estimate
        fields = (
            "id",
            "product_id",
            "period",
            "cost_min",
            "cost_max",
            "currency",
            "policy_version",
        )
        read_only_fields = fields


@api_view(["POST"])
def create_estimate(request: Request) -> Response:
    if not isinstance(request.user, User) or not request.user.is_active:
        return Response({"error": "Не найдено"}, status=status.HTTP_404_NOT_FOUND)
    serializer = EstimateRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    product_id: UUID = serializer.validated_data["product_id"]
    period: date = serializer.validated_data["period"]
    try:
        estimate = request_team_estimate(
            actor=request.user,
            product_id=product_id,
            period=period,
        )
    except PermissionDenied:
        return Response({"error": "Доступ запрещён"}, status=status.HTTP_403_FORBIDDEN)
    except FinanceRateLimited:
        return Response(
            {"error": "Расчёт временно недоступен"},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    except FinanceUnavailable:
        return Response(
            {"error": "Расчёт временно недоступен"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response(SafeEstimateSerializer(estimate).data, status=status.HTTP_201_CREATED)
