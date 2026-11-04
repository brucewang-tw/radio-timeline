"""TK-14：自動重試 1／5 分鐘、第 3 次失敗即 failed、逾時（真 PostgreSQL＋凍結時間）。"""
import threading
from datetime import UTC, datetime, timedelta

from worker.tests.test_transcribe_worker import SPEECH, FakeEngine, factory, imported, tr  # noqa: F401
from worker.transcribe import retry
from worker.transcribe.engine import TranscriptionError
from worker.transcribe.worker import TranscriptionWorker

T0 = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


def test_next_state_unit():
    assert retry.next_state(1, T0) == ("retry_wait", T0 + timedelta(minutes=1))
    assert retry.next_state(2, T0) == ("retry_wait", T0 + timedelta(minutes=5))
    assert retry.next_state(3, T0) == ("failed", None)
    assert retry.timeout_seconds(10_000) == 120 and retry.timeout_seconds(60_000) == 300


def test_T019_T020_retry_schedule(factory, tmp_path):  # noqa: F811
    store = imported(factory, tmp_path)
    clk = Clock()
    eng = FakeEngine(exc=TranscriptionError("boom"))
    w = TranscriptionWorker(factory, eng, str(store), now=clk)

    # 第 1 次失敗 → retry_wait，1 分鐘後
    assert [o.status for o in w.tick()] == ["retry_wait"]
    (t,) = tr(factory)
    assert (t.status, t.retry_count) == ("retry_wait", 1)
    assert t.next_retry_at == T0 + timedelta(minutes=1)
    assert "boom" in t.last_error
    clk.t = T0 + timedelta(seconds=59)
    assert w.tick() == [] and tr(factory)[0].status == "retry_wait"  # 未到期不重試
    clk.t = T0 + timedelta(minutes=1)
    # 第 2 次失敗 → retry_wait，5 分鐘後
    assert [o.status for o in w.tick()] == ["retry_wait"] and len(eng.calls) == 2
    (t,) = tr(factory)
    assert (t.retry_count, t.next_retry_at) == (2, clk.t + timedelta(minutes=5))
    t2 = clk.t
    clk.t = t2 + timedelta(minutes=4, seconds=59)
    assert w.tick() == []
    clk.t = t2 + timedelta(minutes=5)
    # 第 3 次失敗 → failed
    assert [o.status for o in w.tick()] == ["failed"] and len(eng.calls) == 3
    (t,) = tr(factory)
    assert (t.status, t.retry_count, t.next_retry_at) == ("failed", 3, None)
    clk.t += timedelta(hours=1)
    assert w.tick() == [] and len(eng.calls) == 3  # failed 不再自動重試


def test_retry_then_success(factory, tmp_path):  # noqa: F811
    store = imported(factory, tmp_path)
    clk = Clock()
    eng = FakeEngine(exc=TranscriptionError("boom"))
    w = TranscriptionWorker(factory, eng, str(store), now=clk)
    w.tick()
    eng.exc, eng.segments = None, SPEECH
    clk.t += timedelta(minutes=1)
    assert [o.status for o in w.tick()] == ["completed"]
    (t,) = tr(factory)
    assert (t.status, t.retry_count, t.next_retry_at, t.last_error) == ("completed", 1, None, None)


class SlowEngine(FakeEngine):
    def __init__(self):
        super().__init__(SPEECH)
        self.release = threading.Event()

    def transcribe(self, path):
        self.release.wait(5)
        return super().transcribe(path)


def test_timeout_is_failure(factory, tmp_path):  # noqa: F811
    store = imported(factory, tmp_path, n=2)
    clk = Clock()
    eng = SlowEngine()
    w = TranscriptionWorker(factory, eng, str(store), now=clk)
    w.timeout_fn = lambda ms: 0.2
    out = w.tick()
    assert [o.status for o in out] == ["retry_wait"] and "timed out" in out[0].error
    # 逾時的引擎仍在跑：不再認領新工作（並行數 1）
    assert w.tick() == []
    assert sorted(t.status for t in tr(factory)) == ["pending", "retry_wait"]
    eng.release.set()
    w._stuck[0].join(2)
    assert [o.status for o in w.tick()] == ["completed"]
