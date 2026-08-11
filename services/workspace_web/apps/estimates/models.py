from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.db import models
from django.utils import timezone


class Estimate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    finance_snapshot_id = models.UUIDField(unique=True, editable=False)
    product_id = models.UUIDField(db_index=True)
    period = models.DateField()
    cost_min = models.DecimalField(max_digits=18, decimal_places=2)
    cost_max = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="RUB", editable=False)
    policy_version = models.UUIDField(editable=False)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="estimates",
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering: ClassVar[list[str]] = ["-period", "-created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=models.Q(currency="RUB"),
                name="estimate_currency_is_rub",
            ),
            models.CheckConstraint(
                condition=models.Q(cost_min__gte=0) & models.Q(cost_max__gt=models.F("cost_min")),
                name="estimate_safe_range_is_valid",
            ),
        ]
