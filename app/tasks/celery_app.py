
from celery import Celery
from app.config import config




celery_app = Celery(
    "document_tasks",
    broker=config.REDIS_URL,
    backend=config.REDIS_URL,
    include=["app.tasks.celery_task"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
)