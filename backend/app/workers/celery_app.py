from celery import Celery
from celery.schedules import crontab
from app.core.config import settings

celery_app = Celery(
    "aamir",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)

celery_app.conf.beat_schedule = {
    "refresh-rankings-daily": {
        "task": "app.workers.tasks.refresh_all_rankings",
        "schedule": crontab(hour=6, minute=0),
    },
    "monitor-rankings-hourly": {
        "task": "app.workers.tasks.monitor_ranking_changes",
        "schedule": crontab(minute=0),
    },
    "auto-optimize-weekly": {
        "task": "app.workers.tasks.auto_optimize_all_projects",
        "schedule": crontab(day_of_week=1, hour=9, minute=0),
    },
}
