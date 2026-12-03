"""T-082：CER 樣本檔不能從任何公開或管理 API 取得。"""

import os
import re
import uuid
from datetime import timedelta

from starlette.routing import Mount

from api.app.main import app
from api.tests.factory import channel, recording

MARKER = b"RT-EVAL-SECRET-9c2e1a"
HEADER = {"X-Remote-User": "tester"}


def _http_routes(routes):
    """含 FastAPI include_router 收進去的 _IncludedRouter。"""
    for route in routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if methods and path:
            yield route
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _http_routes(original.routes)
        nested = getattr(route, "routes", None)
        if nested:
            yield from _http_routes(nested)


def _fill(path: str, recording_id: str) -> str:
    path = path.replace("{recording_id}", recording_id)
    return re.sub(r"\{[^}]+\}", str(uuid.uuid4()), path)


def test_T082_eval_bytes_absent_from_every_public_and_admin_route(
    client, db_session, tmp_path, monkeypatch,
):
    nested_eval = tmp_path / "eval-root"
    nested_store = nested_eval / "audio"
    nested_store.mkdir(parents=True)
    (nested_store / "clip.mp3").write_bytes(MARKER)
    (nested_eval / "manifest.jsonl").write_text(
        '{"file": "audio/clip.mp3", "reference": "RT-EVAL-SECRET-9c2e1a"}\n',
        encoding="utf-8",
    )
    sibling_store = tmp_path / "storage"
    sibling_eval = tmp_path / "eval"
    sibling_store.mkdir()
    sibling_eval.mkdir()
    sibling_clip = sibling_eval / "118100_20261111_013015.mp3"
    sibling_clip.write_bytes(MARKER)
    (sibling_eval / "manifest.jsonl").write_text(
        '{"file": "118100_20261111_013015.mp3", "reference": "RT-EVAL-SECRET-9c2e1a"}\n',
        encoding="utf-8",
    )

    ch = channel(db_session, key="t082eval")
    monkeypatch.setenv("EVAL_ROOT", str(nested_eval))
    monkeypatch.setenv("STORAGE_ROOT", str(nested_store))
    inside, _ = recording(db_session, ch, storage_key="clip.mp3", source_path="/audio/not-eval.mp3")
    res = client.get(f"/api/recordings/{inside.id}/audio", headers=HEADER)
    assert res.status_code == 404
    assert MARKER not in res.content

    monkeypatch.setenv("EVAL_ROOT", str(sibling_eval))
    monkeypatch.setenv("STORAGE_ROOT", str(sibling_store))
    outside, _ = recording(
        db_session, ch, ago=timedelta(minutes=20),
        storage_key=os.path.relpath(sibling_clip, sibling_store),
        source_path="/audio/not-eval-2.mp3",
    )
    res = client.get(f"/api/recordings/{outside.id}/audio", headers=HEADER)
    assert res.status_code == 404
    assert MARKER not in res.content
    assert str(sibling_eval) not in res.text

    routes = list(_http_routes(app.routes))
    paths = {route.path for route in routes}
    assert "/api/channels" in paths
    assert "/api/recordings/{recording_id}/audio" in paths
    assert "/api/admin/whoami" in paths
    assert "/api/admin/import-jobs" in paths
    assert not any(isinstance(route, Mount) for route in app.routes)
    assert not any(isinstance(route, Mount) for route in routes)

    seen = set()
    for route in routes:
        for method in sorted(route.methods):
            if method not in {"GET", "HEAD"}:
                continue
            url = _fill(route.path, str(outside.id))
            seen.add((method, route.path))
            response = client.request(method, url, headers=HEADER)
            assert MARKER not in response.content, (method, url, response.status_code)
            assert "RT-EVAL-SECRET-9c2e1a" not in response.text
            assert str(sibling_eval) not in response.text
            assert str(nested_eval) not in response.text
    assert ("GET", "/api/recordings/{recording_id}/audio") in seen
    assert ("GET", "/api/admin/channels") in seen
    assert ("GET", "/api/health") in seen
