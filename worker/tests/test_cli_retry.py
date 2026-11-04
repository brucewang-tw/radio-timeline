"""TK-15：手動重試 CLI（真 PostgreSQL；透過 main() 驗證結束碼）。"""
import json

from sqlalchemy import update

from api.app.models import Transcription
from worker.__main__ import main
from worker.tests.test_transcribe_worker import factory, imported, tr  # noqa: F401


def setstate(f, **kw):
    with f.begin() as s:
        s.execute(update(Transcription).values(**kw))


def run(monkeypatch, capsys, *args):
    import os
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    rc = main(["retry", *args])
    return rc, json.loads(capsys.readouterr().out)


def test_failed_to_pending(factory, tmp_path, monkeypatch, capsys):  # noqa: F811
    imported(factory, tmp_path)
    setstate(factory, status="failed", retry_count=3, last_error="boom")
    (t,) = tr(factory)
    rc, out = run(monkeypatch, capsys, str(t.id))
    assert rc == 0 and out["status"] == "pending" and out["retry_count"] == 0
    (t,) = tr(factory)
    assert (t.status, t.retry_count, t.next_retry_at, t.last_error) == ("pending", 0, None, None)


def test_processing_rejected(factory, tmp_path, monkeypatch, capsys):  # noqa: F811
    imported(factory, tmp_path)
    setstate(factory, status="processing")
    (t,) = tr(factory)
    rc, out = run(monkeypatch, capsys, str(t.id))
    assert rc != 0 and not out["ok"] and tr(factory)[0].status == "processing"


def test_other_states_rejected(factory, tmp_path, monkeypatch, capsys):  # noqa: F811
    imported(factory, tmp_path)
    (t,) = tr(factory)
    for st in ("pending", "retry_wait"):
        setstate(factory, status=st, retry_count=1)
        rc, _ = run(monkeypatch, capsys, str(t.id))
        assert rc != 0 and tr(factory)[0].status == st


def test_completed_needs_force(factory, tmp_path, monkeypatch, capsys):  # noqa: F811
    imported(factory, tmp_path)
    setstate(factory, status="completed", retry_count=1, full_text="x")
    (t,) = tr(factory)
    rc, out = run(monkeypatch, capsys, str(t.id))
    assert rc == 4 and "--force" in out["message"] and tr(factory)[0].status == "completed"
    rc, out = run(monkeypatch, capsys, str(t.id), "--force")
    assert rc == 0 and (tr(factory)[0].status, tr(factory)[0].retry_count) == ("pending", 0)


def test_unknown_and_bad_id(factory, monkeypatch, capsys):  # noqa: F811
    assert run(monkeypatch, capsys, "00000000-0000-0000-0000-000000000000")[0] == 2
    assert run(monkeypatch, capsys, "not-a-uuid")[0] == 2
