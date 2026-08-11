from uuid import UUID

from celery import shared_task

from .services import scan_attachment


@shared_task(acks_late=True, reject_on_worker_lost=True)  # type: ignore[untyped-decorator]
def scan_attachment_task(attachment_id: str) -> None:
    scan_attachment(UUID(attachment_id))
