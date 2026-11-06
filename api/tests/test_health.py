"""TK-04（app/health 部分）：200／DB 斷線 503／統一錯誤格式。"""
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.app.db import get_session
from api.app.main import app


def test_health_ok(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    b = r.json()
    assert b["db"] == "ok" and b["status"] in ("ok", "warn")
    assert set(b["queue"]) == {"pending", "failed"}
    assert "last_import_at" in b and "disk_used_pct" in b


def test_health_db_down_503():
    eng = create_engine("postgresql+psycopg://x:y@127.0.0.1:1/none",
                        connect_args={"connect_timeout": 1})

    def bad():
        with Session(eng) as s:
            yield s
    app.dependency_overrides[get_session] = bad
    try:
        r = TestClient(app).get("/api/health")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 503
    assert r.json()["status"] == "error" and r.json()["db"] == "error"


def test_unknown_route_unified_error():
    r = TestClient(app).get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_admin_not_exposed():
    """尚未實作的管理路由維持 404。whoami 見 test_admin_actor。"""
    assert TestClient(app).get("/api/admin/settings").status_code == 404
