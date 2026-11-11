"""TK-32：ADMIN_ALLOW_CIDRS 渲染，以及 htpasswd／env 不輪替、不把明文寫進 htpasswd。"""

import importlib.util
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "admin_access", ROOT / "deploy" / "nginx" / "admin_access.py"
)
admin_access = importlib.util.module_from_spec(_SPEC)
assert _SPEC.loader is not None
_SPEC.loader.exec_module(admin_access)


def test_allow_directives_default_and_canonical():
    lines = admin_access.allow_directives(admin_access.DEFAULT_ADMIN_ALLOW_CIDRS)
    assert lines == [
        "allow 127.0.0.1;",
        "allow ::1;",
        "allow 192.168.0.0/16;",
        "allow 10.0.0.0/8;",
        "allow 172.16.0.0/12;",
    ]
    assert admin_access.allow_directives(" 10.8.0.5/24 , ::1 ") == [
        "allow 10.8.0.0/24;",
        "allow ::1;",
    ]
    for line in lines:
        assert line.startswith("allow ") and line.endswith(";")
        assert "\n" not in line


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "0.0.0.0/0",
        "::/0",
        "127.0.0.1; deny all",
        "127.0.0.1\nallow 1.2.3.4;",
        "not-an-ip",
    ],
)
def test_allow_directives_rejects_injection_and_default_route(raw):
    with pytest.raises(ValueError):
        admin_access.allow_directives(raw)


def test_env_example_uses_the_default_cidrs():
    text = (ROOT / ".env.example").read_text()
    assert f"ADMIN_ALLOW_CIDRS={admin_access.DEFAULT_ADMIN_ALLOW_CIDRS}" in text
    assert "ADMIN_PASSWORD=" not in text


def _password_line(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("ADMIN_PASSWORD="))


def test_provision_generates_once_and_does_not_rotate(tmp_path, capsys):
    env = tmp_path / "env"
    env.write_text("DATABASE_URL=postgresql+psycopg://radio:keep@127.0.0.1/db\n")
    os.chmod(env, 0o600)
    ht = tmp_path / "htpasswd"
    allow = tmp_path / "allow.conf"
    first = admin_access.provision(env, ht, allow)
    captured = capsys.readouterr()
    password_line = _password_line(env.read_text())
    password = admin_access.unquote(password_line.split("=", 1)[1])
    assert password not in captured.out
    assert password not in captured.err
    assert password not in ht.read_text()
    assert ht.read_text().startswith("admin:")
    assert "allow 192.168.0.0/16;" in allow.read_text()
    assert "allow 0.0.0.0/0;" not in allow.read_text()
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    assert stat.S_IMODE(ht.stat().st_mode) == 0o640
    assert first["generated_password"] is True
    assert "DATABASE_URL=postgresql+psycopg://radio:keep@127.0.0.1/db" in env.read_text()

    again = admin_access.provision(env, ht, allow)
    assert again["generated_password"] is False
    assert _password_line(env.read_text()) == password_line
    assert "不輪替" in capsys.readouterr().err


def test_provision_keeps_existing_password_user_and_cidrs(tmp_path, capsys):
    env = tmp_path / "env"
    env.write_text(
        "\n".join([
            "DATABASE_URL=postgresql+psycopg://radio:keep@127.0.0.1/db",
            "ADMIN_USER=ops",
            "ADMIN_PASSWORD=s3cret-keep",
            "ADMIN_ALLOW_CIDRS=10.9.0.0/16",
            "",
        ])
    )
    before = env.read_text()
    ht = tmp_path / "htpasswd"
    allow = tmp_path / "allow.conf"
    admin_access.provision(env, ht, allow)
    captured = capsys.readouterr()
    assert "s3cret-keep" not in captured.out
    assert "s3cret-keep" not in captured.err
    assert "s3cret-keep" not in ht.read_text()
    assert ht.read_text().startswith("ops:")
    assert allow.read_text().strip().endswith("allow 10.9.0.0/16;")
    assert "192.168.0.0/16" not in allow.read_text()
    assert "ADMIN_PASSWORD=s3cret-keep" in env.read_text()
    assert "DATABASE_URL=postgresql+psycopg://radio:keep@127.0.0.1/db" in env.read_text()
    # 既有密碼那一行不被改寫（也不另外加引號）。
    assert _password_line(env.read_text()) == _password_line(before)


def test_write_htpasswd_allows_password_equal_to_username(tmp_path):
    ht = tmp_path / "htpasswd"
    admin_access.write_htpasswd(ht, "admin", "admin")
    body = ht.read_text()
    username, hashed = body.strip().split(":", 1)
    assert username == "admin"
    assert hashed != "admin"
    assert not admin_access._htpasswd_has_plaintext(body, "admin")
    assert stat.S_IMODE(ht.stat().st_mode) == 0o640


def test_write_htpasswd_rejects_plaintext_hash(tmp_path, monkeypatch):
    def fake_run(args, input=None, **kwargs):
        Path(args[3]).write_text(f"{args[4]}:{input.strip()}\n")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(admin_access.subprocess, "run", fake_run)
    ht = tmp_path / "htpasswd"
    with pytest.raises(admin_access.ProvisionError, match="plaintext"):
        admin_access.write_htpasswd(ht, "admin", "admin")
    assert not ht.exists()

    def fake_unrecognized(args, input=None, **kwargs):
        Path(args[3]).write_text("ops:still-plaintext\n")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(admin_access.subprocess, "run", fake_unrecognized)
    with pytest.raises(admin_access.ProvisionError, match="plaintext"):
        admin_access.write_htpasswd(ht, "ops", "different-secret")
    assert not ht.exists()


def test_provision_rejects_bad_cidrs_without_rewriting_env(tmp_path):
    env = tmp_path / "env"
    env.write_text("ADMIN_USER=admin\nADMIN_PASSWORD=keep-me\nADMIN_ALLOW_CIDRS=0.0.0.0/0\n")
    before = env.read_text()
    with pytest.raises(ValueError):
        admin_access.provision(env, tmp_path / "ht", tmp_path / "allow")
    assert env.read_text() == before
    assert not (tmp_path / "ht").exists()
