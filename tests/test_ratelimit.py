"""API 限速與查詢計數：假時鐘 + 假 urlopen，不連網。"""
import io
import json
import urllib.error

import pytest

from solare import advisor as A


class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def time(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


class Resp(io.BytesIO):
    def __init__(self, headers):
        super().__init__(json.dumps({"ok": 1}).encode())
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def env(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(A.time, "time", clock.time)
    monkeypatch.setattr(A.time, "sleep", clock.sleep)
    monkeypatch.setenv("DA_API_KEY", "test")
    A._sent.clear()
    A.set_deadline(None)
    A._stats.update(requests=0, throttled=0, minute_remaining=None, daily_remaining=None)
    script = []

    def fake_urlopen(req, timeout):
        clock.t += 0.01
        item = script.pop(0) if script else {"X-RateLimit-Remaining": "50", "X-RateLimit-Daily-Remaining": "4000"}
        if isinstance(item, Exception):
            raise item
        return Resp(item)
    monkeypatch.setattr(A.urllib.request, "urlopen", fake_urlopen)
    return clock, script


def test_burst_without_waiting(env):
    clock, _ = env
    for _ in range(4):           # 進場查兩位隊友的量：不應該每次等 1 秒
        A.api_get("/matches")
    assert clock.slept == []


def test_never_exceeds_55_per_minute(env):
    clock, _ = env
    for _ in range(120):
        A.api_get("/matches")
    times = list(A._sent)
    # 任何 60 秒視窗內都不超過 RATE_MAX
    for i, t in enumerate(times):
        assert sum(1 for u in times if t <= u < t + 60) <= A.RATE_MAX


def test_stats_and_take_resets(env):
    clock, script = env
    hdr = {"X-RateLimit-Remaining": "1", "X-RateLimit-Daily-Remaining": "4990"}
    err = urllib.error.HTTPError("u", 429, "Too Many", {"Retry-After": "2"}, None)
    script += [err, hdr, hdr]
    A.api_get("/a")
    A.api_get("/b")
    s = A.take_stats()
    assert s["requests"] == 3 and s["throttled"] == 1
    assert s["daily_remaining"] == 4990 and s["minute_remaining"] == 1
    assert 2 in clock.slept                     # 依 Retry-After 等待
    assert A.take_stats()["requests"] == 0      # 取走後歸零


def test_stops_when_daily_quota_low(env):
    _, script = env
    script.append({"X-RateLimit-Daily-Remaining": "10"})
    A.api_get("/a")
    with pytest.raises(A.AdvisorError):
        A.api_get("/b")
