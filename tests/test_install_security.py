"""T-083／T-084 正式模式拒絕弱密碼與過寬來源；T-085 自簽 HTTPS。"""

import os
import shutil
import socket
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STRONG = "Correct-Horse-Battery"


def write_env(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")


def install(env_file: Path, mode: str, **extra: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["RADIO_INSTALL_SECURITY_ONLY"] = "1"
    env["RADIO_ENV_FILE"] = str(env_file)
    env.pop("RADIO_INSTALL_SOURCE", None)
    env.pop("RADIO_HTPASSWD_FILE", None)
    env.update(extra)
    return subprocess.run(
        ["bash", str(ROOT / "deploy" / "install.sh"), "--mode", mode],
        cwd=ROOT, env=env, capture_output=True, text=True, check=False,
    )


def test_T083_prod_rejects_admin_equal_and_short(tmp_path: Path) -> None:
    app = tmp_path / "app"
    cases = [
        ("ADMIN_USER=admin\nADMIN_PASSWORD=admin\nRADIO_MODE=prod\n", "與帳號相同", "admin"),
        (
            "ADMIN_USER=longusername1\nADMIN_PASSWORD=longusername1\nRADIO_MODE=prod\n",
            "與帳號相同",
            "longusername1",
        ),
        (
            "ADMIN_USER=ops\nADMIN_PASSWORD=shortpw\nRADIO_MODE=prod\n",
            "少於 12 個字元",
            "shortpw",
        ),
    ]
    for body, reason, secret in cases:
        envf = tmp_path / "env"
        write_env(envf, body)
        proc = install(envf, "prod", RADIO_APP_ROOT=str(app))
        text = proc.stdout + proc.stderr
        assert proc.returncode == 3, text
        assert reason in proc.stderr
        assert secret not in text
        assert "install done" not in text
        assert not app.exists()


def test_mode_flag_conflict_stops_before_changes(tmp_path: Path) -> None:
    app = tmp_path / "app"
    envf = tmp_path / "env"
    original = f"ADMIN_USER=ops\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=test\n"
    write_env(envf, original)
    conflict = install(envf, "prod", RADIO_APP_ROOT=str(app))
    text = conflict.stdout + conflict.stderr
    assert conflict.returncode == 1, text
    assert "RADIO_MODE=test" in conflict.stderr
    assert "--mode prod" in conflict.stderr
    assert "不帶 --mode" in conflict.stderr
    assert "不會自動覆寫" in conflict.stderr
    assert STRONG not in text
    assert not app.exists()
    assert envf.read_text(encoding="utf-8") == original

    agreed = install(envf, "test", RADIO_APP_ROOT=str(app))
    assert agreed.returncode == 0, agreed.stderr
    assert envf.read_text(encoding="utf-8") == original

    downgrade = tmp_path / "prod-env"
    write_env(downgrade, f"ADMIN_USER=ops\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=prod\n")
    blocked = install(downgrade, "test", RADIO_APP_ROOT=str(tmp_path / "other"))
    assert blocked.returncode == 1, blocked.stderr
    assert "RADIO_MODE=prod" in blocked.stderr
    assert "--mode test" in blocked.stderr
    assert not (tmp_path / "other").exists()


def test_T083_test_mode_warns_and_continues(tmp_path: Path) -> None:
    envf = tmp_path / "env"
    write_env(envf, "ADMIN_USER=admin\nADMIN_PASSWORD=admin\nRADIO_MODE=test\n")
    proc = install(envf, "test")
    text = proc.stdout + proc.stderr
    assert proc.returncode == 0, text
    assert "警告：" in proc.stderr
    assert "test 模式仍繼續" in proc.stderr
    assert "admin" not in text
    assert "install done" not in text


def test_T084_prod_rejects_world_cidrs(tmp_path: Path) -> None:
    for cidr in ("0.0.0.0/0", "::/0"):
        envf = tmp_path / "env"
        write_env(
            envf,
            f"ADMIN_USER=ops\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=prod\n"
            f"ADMIN_ALLOW_CIDRS={cidr}\n",
        )
        proc = install(envf, "prod")
        text = proc.stdout + proc.stderr
        assert proc.returncode == 3, text
        assert cidr in proc.stderr
        assert STRONG not in text
    envf = tmp_path / "warn"
    write_env(
        envf,
        f"ADMIN_USER=ops\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=test\n"
        "ADMIN_ALLOW_CIDRS=0.0.0.0/0\n",
    )
    warned = install(envf, "test")
    assert warned.returncode == 0, warned.stderr
    assert "警告：" in warned.stderr
    assert "0.0.0.0/0" in warned.stderr
    assert STRONG not in warned.stdout + warned.stderr


def test_letsencrypt_is_not_success(tmp_path: Path) -> None:
    envf = tmp_path / "env"
    write_env(
        envf,
        f"ADMIN_USER=ops\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=prod\nTLS_MODE=letsencrypt\n",
    )
    proc = install(envf, "prod")
    assert proc.returncode == 1, proc.stderr
    assert "尚未支援" in proc.stderr
    assert STRONG not in proc.stdout + proc.stderr


def test_htpasswd_weak_hash_without_printing_it(tmp_path: Path) -> None:
    ht = tmp_path / "htpasswd"
    subprocess.run(
        ["htpasswd", "-cmb", str(ht), "admin", "password"],
        check=True, capture_output=True, text=True,
    )
    envf = tmp_path / "env"
    write_env(envf, "ADMIN_USER=admin\nRADIO_MODE=prod\n")
    proc = install(envf, "prod", RADIO_HTPASSWD_FILE=str(ht))
    text = proc.stdout + proc.stderr
    assert proc.returncode == 3, text
    assert "現有 htpasswd 對上常見弱密碼" in proc.stderr
    assert "password" not in text


def test_env_password_is_the_source_of_truth(tmp_path: Path) -> None:
    ht = tmp_path / "htpasswd"
    subprocess.run(
        ["htpasswd", "-cmb", str(ht), "admin", "password"],
        check=True, capture_output=True, text=True,
    )
    envf = tmp_path / "env"
    write_env(envf, f"ADMIN_USER=admin\nADMIN_PASSWORD={STRONG}\nRADIO_MODE=prod\n")
    proc = install(envf, "prod", RADIO_HTPASSWD_FILE=str(ht))
    assert proc.returncode == 0, proc.stderr


def test_selfsigned_cert_is_not_overwritten(tmp_path: Path) -> None:
    cert = tmp_path / "radio-timeline.crt"
    key = tmp_path / "radio-timeline.key"
    script = ROOT / "deploy" / "nginx" / "render_site.py"
    subprocess.run(
        ["python3", str(script), "ensure-selfsigned", "--cert", str(cert), "--key", str(key)],
        check=True, cwd=ROOT,
    )
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    marker = cert.read_bytes()
    subprocess.run(
        ["python3", str(script), "ensure-selfsigned", "--cert", str(cert), "--key", str(key)],
        check=True, cwd=ROOT,
    )
    assert cert.read_bytes() == marker
    assert stat.S_IMODE(key.stat().st_mode) == 0o600


def test_T085_nginx_selfsigned_redirect_and_admin_auth(tmp_path: Path) -> None:
    nginx = shutil.which("nginx")
    if nginx is None:
        pytest.skip("nginx 不在")
    cert = tmp_path / "radio-timeline.crt"
    key = tmp_path / "radio-timeline.key"
    script = ROOT / "deploy" / "nginx" / "render_site.py"
    subprocess.run(
        ["python3", str(script), "ensure-selfsigned", "--cert", str(cert), "--key", str(key),
         "--domain", "radio-timeline"],
        check=True, cwd=ROOT,
    )
    site = tmp_path / "site-443.conf"
    subprocess.run(
        ["python3", str(script), "render", "--tls-mode", "selfsigned",
         "--cert", str(cert), "--key", str(key), "--output", str(site)],
        check=True, cwd=ROOT,
    )
    produced = site.read_text(encoding="utf-8")
    assert "listen 443 ssl" in produced
    assert "return 301 https://$host$request_uri;" in produced
    assert "radio-timeline-admin-auth.conf" in produced
    assert "location = /admin" in produced
    assert "location ^~ /api/admin/" in produced

    http_port = _free_port()
    https_port = _free_port()
    runtime = tmp_path / "site-runtime.conf"
    subprocess.run(
        ["python3", str(script), "render", "--tls-mode", "selfsigned",
         "--cert", str(cert), "--key", str(key),
         "--http-port", str(http_port), "--https-port", str(https_port),
         "--output", str(runtime)],
        check=True, cwd=ROOT,
    )
    allow = tmp_path / "allow.conf"
    allow.write_text("allow 127.0.0.1;\n", encoding="utf-8")
    ht = tmp_path / "htpasswd"
    subprocess.run(
        ["htpasswd", "-cmb", str(ht), "ops", STRONG],
        check=True, capture_output=True, text=True,
    )
    auth = (ROOT / "deploy" / "nginx" / "admin-auth.conf").read_text(encoding="utf-8")
    auth = auth.replace("/etc/nginx/snippets/radio-timeline-admin-allow.conf", str(allow))
    auth = auth.replace("/etc/nginx/radio-timeline.htpasswd", str(ht))
    auth_file = tmp_path / "admin-auth.conf"
    auth_file.write_text(auth, encoding="utf-8")
    rendered = runtime.read_text(encoding="utf-8").replace(
        "/etc/nginx/snippets/radio-timeline-admin-auth.conf", str(auth_file),
    )
    runtime.write_text(rendered, encoding="utf-8")
    for name in ("client_body", "proxy", "fastcgi", "uwsgi", "scgi"):
        (tmp_path / name).mkdir()
    nginx_conf = tmp_path / "nginx.conf"
    nginx_conf.write_text(textwrap.dedent(f"""
        worker_processes 1;
        error_log {tmp_path}/error.log info;
        pid {tmp_path}/nginx.pid;
        events {{ worker_connections 32; }}
        http {{
          access_log off;
          client_body_temp_path {tmp_path}/client_body;
          proxy_temp_path {tmp_path}/proxy;
          fastcgi_temp_path {tmp_path}/fastcgi;
          uwsgi_temp_path {tmp_path}/uwsgi;
          scgi_temp_path {tmp_path}/scgi;
          include {runtime};
        }}
    """), encoding="utf-8")
    check = subprocess.run(
        [nginx, "-t", "-c", str(nginx_conf), "-p", str(tmp_path)],
        capture_output=True, text=True, check=False,
    )
    assert check.returncode == 0, check.stderr
    subprocess.run(
        [nginx, "-c", str(nginx_conf), "-p", str(tmp_path)],
        check=True, capture_output=True, text=True,
    )
    try:
        redirect = subprocess.run(
            ["curl", "-sI", f"http://127.0.0.1:{http_port}/admin"],
            check=True, capture_output=True, text=True,
        )
        assert " 301 " in redirect.stdout
        assert "https://" in redirect.stdout.lower()
        denied = subprocess.run(
            ["curl", "-skI", f"https://127.0.0.1:{https_port}/admin"],
            check=True, capture_output=True, text=True,
        )
        assert " 401 " in denied.stdout
        authed = subprocess.run(
            ["curl", "-skI", "-u", f"ops:{STRONG}", f"https://127.0.0.1:{https_port}/admin"],
            check=True, capture_output=True, text=True,
        )
        assert " 401 " not in authed.stdout
        assert " 403 " not in authed.stdout
    finally:
        subprocess.run(
            [nginx, "-s", "stop", "-c", str(nginx_conf), "-p", str(tmp_path)],
            check=False, capture_output=True, text=True,
        )


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
