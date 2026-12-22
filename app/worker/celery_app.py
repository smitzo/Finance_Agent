"""Celery application configuration."""

from celery import Celery

from app.config import get_settings
from app.observability import configure_logging

settings = get_settings()
configure_logging()

celery_app = Celery(
    "freightflow",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.worker.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Nothing reads task results: the bill row is the record of work. Only
    # failures are kept in the result backend (for a day) for inspection.
    task_ignore_result=True,
    task_store_errors_even_if_ignored=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_hijack_root_logger=False,
    broker_connection_retry_on_startup=True,
    result_expires=86_400,
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=True,
)
