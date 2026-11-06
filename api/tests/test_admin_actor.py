"""TK-32：X-Remote-User → actor。依賴不碰資料庫，所以不需要 TEST_DATABASE_URL。"""

import pytest
from fastapi.testclient import TestClient

from api.app.actor import require_actor
from api.app.errors import ApiError
from api.app.main import app


@pytest.fixture
def api():
    return TestClient(app)


def test_whoami_missing_header_401(api):
    r = api.get("/api/admin/whoami")
    assert r.status_code == 401
    body = r.json()["error"]
    assert body["code"] == "UNAUTHORIZED"
    assert body["message"] == "未驗證"
    assert body["details"] == {}


def test_whoami_blank_header_401(api):
    for value in ("", "   ", "\t"):
        r = api.get("/api/admin/whoami", headers={"X-Remote-User": value})
        assert r.status_code == 401, repr(value)
        assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_whoami_rejects_control_and_overlong(api):
    assert api.get("/api/admin/whoami", headers={"X-Remote-User": "ab\x01c"}).status_code == 401
    assert api.get("/api/admin/whoami", headers={"X-Remote-User": "a" * 65}).status_code == 401
    ok = api.get("/api/admin/whoami", headers={"X-Remote-User": "a" * 64})
    assert ok.status_code == 200
    assert ok.json() == {"actor": "a" * 64}


def test_whoami_returns_actor(api):
    r = api.get("/api/admin/whoami", headers={"X-Remote-User": "  ops  "})
    assert r.status_code == 200
    assert r.json() == {"actor": "ops"}


def test_require_actor_strips_and_rejects_blank():
    assert require_actor("  ops  ") == "ops"
    assert require_actor("管理員") == "管理員"
    for value in (None, "", "   ", "\u3000", "ab\x01c", "a" * 65):
        with pytest.raises(ApiError) as exc:
            require_actor(value)
        assert exc.value.status == 401
        assert exc.value.code == "UNAUTHORIZED"


def test_unimplemented_admin_route_stays_404(api):
    assert api.get("/api/admin/settings").status_code == 404
    # TK-34 已實作頻道清單；沒帶 actor 是 401，不是 404。
    assert api.get("/api/admin/channels").status_code == 401


def test_public_routes_do_not_use_actor_dependency(api):
    missing = api.get("/api/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "NOT_FOUND"
    seen_health = False
    for included in app.routes:
        for route in included.original_router.routes:
            calls = [dep.call for dep in route.dependant.dependencies]
            if route.path == "/api/health":
                seen_health = True
                assert require_actor not in calls
            if route.path.startswith("/api/admin"):
                assert require_actor in calls
    assert seen_health
