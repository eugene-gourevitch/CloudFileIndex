"""Celery application configuration."""

from celery import Celery

from ..core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "cloudfileindex",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"]
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=3600,  # 1 hour max per task
    worker_prefetch_multiplier=1,  # One task at a time for memory
    task_routes={
        "app.workers.tasks.analyze_*": {"queue": "analysis"},
        "app.workers.tasks.sync_*": {"queue": "sync"},
    }
)
