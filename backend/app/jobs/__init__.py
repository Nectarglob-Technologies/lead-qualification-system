"""Background jobs (Step 21): Celery worker + Celery Beat, with Memurai / Redis.

    runner.py      run a job once: a Redis lock (never two copies at once) and its status
    rounds.py      what each job does (the same code the manual worker scripts use)
    registry.py    the list of jobs and how often they run
    celery_app.py  the Celery application, its tasks and the Beat schedule

Start them with scripts\\run_worker.ps1 and scripts\\run_scheduler.ps1.
"""
