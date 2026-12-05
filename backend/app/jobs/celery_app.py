"""The Celery application: one task that runs a registered job, and the Beat schedule.

    scripts\\run_worker.ps1     celery worker (solo pool: the Windows-safe mode)
    scripts\\run_scheduler.ps1  celery beat (the clock that starts the jobs on time)

Messages go through Memurai / Redis (REDIS_URL). A repeating job's message expires before
the next one is due, so a slow or stopped worker never builds up a backlog; the Redis lock in
runner.py makes sure two copies of the same job never run at once.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.jobs.registry import BY_NAME, JOBS, interval
from app.jobs.runner import run_job

TASK = "lqa.run_job"


def _redis(settings):
    import redis

    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def beat_schedule() -> dict:
    schedule = {}
    for job in JOBS:
        if job.every_seconds:
            schedule[job.name] = {
                "task": TASK,
                "schedule": interval(job),
                "args": (job.name,),
                "options": {"expires": max(1, job.every_seconds - 1)},
            }
        else:
            hour, minute = job.daily_at
            schedule[job.name] = {
                "task": TASK,
                "schedule": crontab(hour=hour, minute=minute),
                "args": (job.name,),
                "options": {"expires": 3600},
            }
    return schedule


def make_celery() -> Celery:
    settings = get_settings()
    setup_logging(settings)
    app = Celery("lqa", broker=settings.redis_url)
    app.conf.update(
        timezone="Asia/Kolkata",
        enable_utc=True,
        task_ignore_result=True,
        task_acks_late=False,  # a job that died half-way is not re-run blindly; next run is
        worker_prefetch_multiplier=1,
        worker_hijack_root_logger=False,
        broker_connection_retry_on_startup=True,
        beat_schedule=beat_schedule(),
    )

    @app.task(name=TASK)
    def run_registered_job(name: str) -> dict:
        job = BY_NAME[name]
        current = get_settings()
        return run_job(
            _redis(current), job.name, lambda: job.run(current), lock_seconds=job.lock_seconds
        )

    return app


celery = make_celery()
