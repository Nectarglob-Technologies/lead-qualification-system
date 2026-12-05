"""Step 21: background jobs: the lock, the status, the schedule (no Redis server needed)."""

from __future__ import annotations

import fnmatch

import pytest

from app.jobs import runner


class FakeRedis:
    """Just enough of redis-py for the runner (set NX EX, hashes, the release script)."""

    def __init__(self):
        self.values: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.values:
            return None
        self.values[key] = value
        return True

    def eval(self, script, numkeys, key, token):
        if self.values.get(key) == token:
            del self.values[key]
            return 1
        return 0

    def hset(self, key, mapping):
        self.hashes.setdefault(key, {}).update({k: str(v) for k, v in mapping.items()})

    def hincrby(self, key, field, amount):
        bucket = self.hashes.setdefault(key, {})
        bucket[field] = str(int(bucket.get(field, 0)) + amount)

    def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    def keys(self, pattern):
        return [k for k in self.values if fnmatch.fnmatch(k, pattern)]


def test_a_job_runs_records_its_status_and_releases_the_lock():
    redis = FakeRedis()
    result = runner.run_job(redis, "demo", lambda: {"sent": 2}, lock_seconds=60)
    assert result["ok"] == "1"
    status = runner.read_status(redis, "demo")
    assert status["ok"] is True and status["summary"] == {"sent": 2}
    assert status["runs"] == 1 and status["failures"] == 0 and status["running"] is False
    assert status["last_started"] and status["last_finished"]
    assert "lqa:job:lock:demo" not in redis.values  # released


def test_a_second_copy_is_skipped_while_the_first_holds_the_lock():
    redis = FakeRedis()
    calls = []

    def first():
        inner = runner.run_job(redis, "demo", lambda: calls.append("second") or {}, lock_seconds=60)
        assert inner == {"name": "demo", "skipped": True}
        calls.append("first")
        return {}

    runner.run_job(redis, "demo", first, lock_seconds=60)
    assert calls == ["first"]
    assert runner.read_status(redis, "demo")["skipped"] == 1


def test_failures_keep_only_safe_error_text():
    redis = FakeRedis()

    def database_down():
        raise ConnectionError("could not connect to postgresql://lq_app:secret@db")

    runner.run_job(redis, "demo", database_down, lock_seconds=60)
    status = runner.read_status(redis, "demo")
    assert status["ok"] is False and status["error"] == "ConnectionError"
    assert "secret" not in str(status)
    assert status["failures"] == 1
    assert "lqa:job:lock:demo" not in redis.values  # released after a failure too

    from app.integrations.email.errors import EmailError

    def refused():
        raise EmailError("config", "Email configuration is incomplete")

    runner.run_job(redis, "demo", refused, lock_seconds=60)
    assert (
        runner.read_status(redis, "demo")["error"]
        == "EmailError: Email configuration is incomplete"
    )


def test_a_lock_taken_over_after_expiry_is_not_released_by_the_old_run():
    redis = FakeRedis()

    def slow():
        redis.values["lqa:job:lock:demo"] = "someone-else"  # our lock expired, another run took it
        return {}

    runner.run_job(redis, "demo", slow, lock_seconds=60)
    assert redis.values["lqa:job:lock:demo"] == "someone-else"


def test_never_ran_reads_as_unknown():
    status = runner.read_status(FakeRedis(), "nothing")
    assert status["ok"] is None and status["runs"] == 0 and status["summary"] is None


def test_registry_names_schedules_and_locks():
    pytest.importorskip("sqlalchemy")
    from app.jobs.registry import JOBS

    names = [job.name for job in JOBS]
    assert len(names) == len(set(names))
    assert {
        "whatsapp_round",
        "email_round",
        "campaign_tick",
        "routing",
        "revisit_due",
        "nightly_rescore",
        "data_retention",
        "watchdog",
    } == set(names)
    for job in JOBS:
        assert (job.every_seconds is None) != (job.daily_at is None), job.name
        if job.every_seconds:
            assert job.lock_seconds > job.every_seconds  # a slow run is never doubled
    by = {job.name: job for job in JOBS}
    assert by["whatsapp_round"].schedule_text == "every 10 seconds"
    assert by["email_round"].schedule_text == "every 1 min"
    assert by["nightly_rescore"].schedule_text == "daily at 02:00 IST"
    assert by["routing"].schedule_text == "every 1 min"
    assert by["revisit_due"].schedule_text == "daily at 08:00 IST"
    assert by["data_retention"].schedule_text == "daily at 03:00 IST"
    assert by["watchdog"].schedule_text == "every 5 min"


def test_beat_schedule_expires_repeating_messages_before_the_next():
    pytest.importorskip("celery")
    pytest.importorskip("sqlalchemy")
    from app.jobs.celery_app import TASK, beat_schedule, celery

    schedule = beat_schedule()
    assert schedule["whatsapp_round"]["options"]["expires"] == 9
    assert schedule["whatsapp_round"]["task"] == TASK
    assert schedule["nightly_rescore"]["schedule"].hour == {2}
    assert celery.conf.timezone == "Asia/Kolkata"
    assert TASK in celery.tasks
