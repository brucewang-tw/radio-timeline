"""依 TLS_MODE 產生 Nginx 站台設定，並在需要時建立自簽憑證。"""

from __future__ import annotations

import argparse
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NONE_FILE = HERE / "radio-timeline.conf"
DOMAIN_RE = re.compile(r"\A[A-Za-z0-9.-]{1,253}\Z")

LOCATIONS = """
    location = /api/admin {
        include /etc/nginx/snippets/radio-timeline-admin-auth.conf;
        proxy_pass http://127.0.0.1:8000;
    }

    location ^~ /api/admin/ {
        include /etc/nginx/snippets/radio-timeline-admin-auth.conf;
        proxy_pass http://127.0.0.1:8000;
    }

    location /api/ {
        auth_basic off;
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Range $http_range;
        proxy_set_header If-Range $http_if_range;
        proxy_buffering off;
        proxy_force_ranges off;
    }

    location = /admin {
        include /etc/nginx/snippets/radio-timeline-admin-auth.conf;
        proxy_pass http://127.0.0.1:3000;
    }

    location ^~ /admin/ {
        include /etc/nginx/snippets/radio-timeline-admin-auth.conf;
        proxy_pass http://127.0.0.1:3000;
    }

    location / {
        auth_basic off;
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
"""


def render(tls_mode: str, cert: str, key: str, http_port: int, https_port: int) -> str:
    if tls_mode == "none":
        return NONE_FILE.read_text(encoding="utf-8")
    if tls_mode not in {"selfsigned", "custom"}:
        raise ValueError(f"TLS_MODE={tls_mode} 不能產生站台設定")
    if not cert or not key:
        raise ValueError("HTTPS 需要憑證與金鑰路徑")
    return f"""# radio-timeline HTTPS。80 轉到 443。/admin 與 /api/admin 仍要內網白名單與 htpasswd。
server {{
    listen {http_port} default_server;
    listen [::]:{http_port} default_server;
    server_name _;
    return 301 https://$host$request_uri;
}}

server {{
    listen {https_port} ssl default_server;
    listen [::]:{https_port} ssl default_server;
    server_name _;
    ssl_certificate {cert};
    ssl_certificate_key {key};
    ssl_protocols TLSv1.2 TLSv1.3;
    autoindex off;
    server_tokens off;
    client_max_body_size 1m;
{LOCATIONS}
}}
"""


def safe_domain(domain: str) -> str:
    domain = (domain or "").strip() or "radio-timeline"
    if not DOMAIN_RE.fullmatch(domain):
        return "radio-timeline"
    return domain


def ensure_selfsigned(cert: Path, key: Path, domain: str) -> bool:
    """兩邊都已存在就不覆寫。只缺一邊則失敗。回傳是否新建立。"""
    if cert.is_file() and key.is_file():
        return False
    if cert.exists() or key.exists():
        raise RuntimeError("憑證或金鑰只存在一個，沒有覆寫。請補齊或刪除後重跑。")
    cert.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
    key.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
    proc = subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-sha256", "-days", "825",
            "-nodes", "-keyout", str(key), "-out", str(cert),
            "-subj", f"/CN={safe_domain(domain)}",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not cert.is_file() or not key.is_file():
        raise RuntimeError("自簽憑證建立失敗")
    os.chmod(key, 0o600)
    os.chmod(cert, 0o644)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="產生 Nginx 站台或自簽憑證")
    sub = parser.add_subparsers(dest="cmd", required=True)
    show = sub.add_parser("render")
    show.add_argument("--tls-mode", required=True)
    show.add_argument("--cert", default="")
    show.add_argument("--key", default="")
    show.add_argument("--http-port", type=int, default=80)
    show.add_argument("--https-port", type=int, default=443)
    show.add_argument("--output", type=Path)
    cert = sub.add_parser("ensure-selfsigned")
    cert.add_argument("--cert", type=Path, required=True)
    cert.add_argument("--key", type=Path, required=True)
    cert.add_argument("--domain", default="radio-timeline")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "ensure-selfsigned":
            created = ensure_selfsigned(args.cert, args.key, args.domain)
            if created:
                print("已建立自簽憑證，金鑰權限 600。", file=sys.stderr)
            else:
                print("已有 TLS 憑證，不覆寫。", file=sys.stderr)
                os.chmod(args.key, stat.S_IRUSR | stat.S_IWUSR)
            return 0
        body = render(args.tls_mode, args.cert, args.key, args.http_port, args.https_port)
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.output:
        args.output.write_text(body, encoding="utf-8")
    else:
        sys.stdout.write(body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
