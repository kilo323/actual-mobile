from celery import Celery
from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "actual_frontend",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks.sync_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=30 * 60,  # 30 minutes
    worker_prefetch_multiplier=1,
    beat_schedule={
        "full-sync-every-5-minutes": {
            "task": "app.tasks.sync_tasks.scheduled_full_sync",
            "schedule": 300.0,  # 5 minutes
        },
        "push-offline-every-30-seconds": {
            "task": "app.tasks.sync_tasks.push_offline_mutations",
            "schedule": 30.0,  # 30 seconds
        },
        "incremental-sync-every-minute": {
            "task": "app.tasks.sync_tasks.incremental_sync",
            "schedule": 60.0,  # 1 minute
        },
    },
)
