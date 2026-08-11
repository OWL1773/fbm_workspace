from django.db import models


class AuditEvent(models.Model):
    sequence_no = models.BigIntegerField(primary_key=True)
    id = models.UUIDField(unique=True)
    timestamp = models.DateTimeField()
    payload = models.JSONField()
    previous_event_hash = models.CharField(max_length=64, null=True)
    event_hash = models.CharField(max_length=64)

    class Meta:
        managed = False
        db_table = '"audit"."event"'
        ordering = ("sequence_no",)
