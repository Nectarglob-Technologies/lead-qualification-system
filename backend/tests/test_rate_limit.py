"""Rate limiter (with a simulated Memurai)."""

from __future__ import annotations

from app.core.rate_limit import KEY_PREFIX, hit


class FakePipeline:
    def __init__(self, store):
        self.store, self.ops = store, []

    def incr(self, key):
        self.ops.append(("incr", key))

    def expire(self, key, seconds):
        self.ops.append(("expire", key, seconds))

    def execute(self):
        results = []
        for op in self.ops:
            if op[0] == "incr":
                self.store[op[1]] = self.store.get(op[1], 0) + 1
                results.append(self.store[op[1]])
            else:
                results.append(True)
        return results


class FakeRedis:
    def __init__(self):
        self.store = {}

    def pipeline(self):
        return FakePipeline(self.store)


class BrokenRedis:
    def pipeline(self):
        raise ConnectionError("Memurai is down")


def test_allows_up_to_the_limit_then_blocks():
    client = FakeRedis()
    results = [hit("login:1.2.3.4", 3, 60, client=client, now=1000.0) for _ in range(4)]
    assert [r.allowed for r in results] == [True, True, True, False]
    assert results[-1].count == 4
    assert results[-1].retry_after == 20  # 1000 s is 40 s into a 60 s window


def test_new_window_starts_fresh():
    client = FakeRedis()
    for _ in range(3):
        hit("login:x", 3, 60, client=client, now=1000.0)
    assert hit("login:x", 3, 60, client=client, now=1000.0).allowed is False
    assert hit("login:x", 3, 60, client=client, now=1021.0).allowed is True  # next window


def test_keys_are_separate_per_client():
    client = FakeRedis()
    for _ in range(3):
        hit("login:a", 3, 60, client=client, now=1000.0)
    assert hit("login:b", 3, 60, client=client, now=1000.0).allowed is True
    assert all(k.startswith(KEY_PREFIX) for k in client.store)


def test_memurai_down_allows_request():
    result = hit("login:x", 1, 60, client=BrokenRedis(), now=1000.0)
    assert result.allowed is True
