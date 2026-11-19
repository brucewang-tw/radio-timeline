"""TK-32：由 /etc/radio-timeline/env 產生 htpasswd 與 Nginx allow 清單。

密碼只寫進環境檔與 htpasswd 雜湊。不印出、不放進程式參數。
ADMIN_PASSWORD 已有非空值時不輪替。
"""

from __future__ import annotations

import argparse
import grp
import ipaddress
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_ADMIN_USER = "admin"
DEFAULT_ADMIN_ALLOW_CIDRS = "127.0.0.1,::1,192.168.0.0/16,10.0.0.0/8,172.16.0.0/12"
USER_RE = re.compile(r"[A-Za-z0-9._@-]{1,64}")
# htpasswd -B 的 bcrypt，以及 apr1。只認雜湊欄，避免密碼等於帳號時誤中 "admin:"。
_HTPASSWD_HASH = re.compile(
    r"\A(?:\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}|\$apr1\$[./A-Za-z0-9]{1,8}\$[./A-Za-z0-9]{22})\Z"
)


class ProvisionError(Exception):
    pass


def allow_directives(raw: str, *, permit_default_route: bool = False) -> list[str]:
    """逗號分隔的 IP／CIDR → `allow ...;`。拒絕空白、控制字元。

    預設拒絕 0.0.0.0/0 與 ::/0。test 模式安裝要繼續時才允許。
    """
    parts = [part.strip() for part in raw.split(",") if part.strip()]
    if not parts:
        raise ValueError("ADMIN_ALLOW_CIDRS is empty")
    lines: list[str] = []
    for part in parts:
        if any(ch.isspace() or ord(ch) < 32 or ch in "{};#'\"" for ch in part):
            raise ValueError("ADMIN_ALLOW_CIDRS entry has whitespace or reserved characters")
        try:
            if "/" in part:
                net = ipaddress.ip_network(part, strict=False)
            else:
                net = None
                rendered = str(ipaddress.ip_address(part))
        except ValueError as exc:
            raise ValueError(f"invalid ADMIN_ALLOW_CIDRS entry: {part}") from exc
        if net is not None:
            if net.prefixlen == 0 and not permit_default_route:
                raise ValueError("ADMIN_ALLOW_CIDRS must not be a default route")
            rendered = str(net)
        lines.append(f"allow {rendered};")
    return lines


def unquote(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    return raw


def quote(value: str) -> str:
    if "'" in value or "\n" in value or "\r" in value:
        raise ProvisionError("refusing to write an env value that contains a quote or newline")
    return f"'{value}'"


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        values[key] = unquote(raw)
    return values


def apply_updates(text: str, updates: dict[str, str]) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for line in text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            out.append(line)
            continue
        key = line.split("=", 1)[0]
        if key in updates:
            if key in seen:
                continue
            seen.add(key)
            out.append(f"{key}={quote(updates[key])}")
        else:
            out.append(line)
    for key, value in updates.items():
        if key not in seen:
            out.append(f"{key}={quote(value)}")
    return "\n".join(out) + "\n"


def _generate_password() -> str:
    if shutil.which("openssl") is None:
        raise ProvisionError("openssl not found")
    proc = subprocess.run(
        ["openssl", "rand", "-base64", "24"],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise ProvisionError("openssl rand failed")
    password = proc.stdout.strip()
    if len(password) < 16 or "'" in password or any(ch.isspace() for ch in password):
        raise ProvisionError("openssl rand returned an unusable value")
    return password


def _write_secret_file(path: Path, text: str, mode: int) -> None:
    path.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    os.chmod(path, mode)


def _nginx_group() -> str | None:
    if os.geteuid() != 0:
        return None
    for name in ("www-data", "nginx"):
        try:
            grp.getgrnam(name)
        except KeyError:
            continue
        return name
    return None


def _htpasswd_has_plaintext(body: str, password: str) -> bool:
    """只看每行 user:hash 的 hash。等於密碼，或不是 bcrypt／apr1，都視為明文。"""
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        username, sep, hashed = line.partition(":")
        if (
            not sep
            or not username
            or hashed == password
            or _HTPASSWD_HASH.fullmatch(hashed) is None
        ):
            return True
    return False


def write_htpasswd(path: Path, user: str, password: str) -> None:
    if shutil.which("htpasswd") is None:
        raise ProvisionError("htpasswd not found; install apache2-utils")
    path.parent.mkdir(parents=True, mode=0o755, exist_ok=True)
    if path.exists():
        path.unlink()
    proc = subprocess.run(
        ["htpasswd", "-Bc", "-i", str(path), user],
        input=password + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = proc.stderr.replace(password, "***").strip()
        raise ProvisionError(f"htpasswd failed: {detail}")
    try:
        body = path.read_text()
    except OSError as exc:
        raise ProvisionError("htpasswd file was not created") from exc
    if _htpasswd_has_plaintext(body, password):
        path.unlink(missing_ok=True)
        raise ProvisionError("htpasswd file contained plaintext; removed")
    os.chmod(path, 0o640)
    group = _nginx_group()
    if group is not None:
        os.chown(path, 0, grp.getgrnam(group).gr_gid)
    verify = subprocess.run(
        ["htpasswd", "-vi", str(path), user],
        input=password + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    if verify.returncode != 0:
        raise ProvisionError("htpasswd verify failed")


def write_allow_file(path: Path, cidrs: str, *, permit_default_route: bool = False) -> None:
    lines = allow_directives(cidrs, permit_default_route=permit_default_route)
    body = (
        "# Generated from ADMIN_ALLOW_CIDRS by deploy/install.sh. Do not edit.\n"
        + "\n".join(lines)
        + "\n"
    )
    _write_secret_file(path, body, 0o644)


def provision(
    env_file: Path,
    htpasswd: Path,
    allow_file: Path,
    *,
    permit_default_route: bool = False,
) -> dict[str, bool | str]:
    if not env_file.is_file():
        raise ProvisionError(f"env file not found: {env_file}")
    values = parse_env(env_file.read_text())
    updates: dict[str, str] = {}
    user = values.get("ADMIN_USER", "")
    if not user:
        user = DEFAULT_ADMIN_USER
        updates["ADMIN_USER"] = user
    if not USER_RE.fullmatch(user):
        raise ProvisionError("ADMIN_USER must match [A-Za-z0-9._@-]{1,64}")
    cidrs = values.get("ADMIN_ALLOW_CIDRS", "")
    if not cidrs:
        cidrs = DEFAULT_ADMIN_ALLOW_CIDRS
        updates["ADMIN_ALLOW_CIDRS"] = cidrs
    allow_directives(cidrs, permit_default_route=permit_default_route)
    password = values.get("ADMIN_PASSWORD", "")
    generated = False
    if not password:
        password = _generate_password()
        updates["ADMIN_PASSWORD"] = password
        generated = True
    if updates:
        _write_secret_file(env_file, apply_updates(env_file.read_text(), updates), 0o600)
    else:
        os.chmod(env_file, 0o600)
    write_htpasswd(htpasswd, user, password)
    write_allow_file(allow_file, cidrs, permit_default_route=permit_default_route)
    if generated:
        print("ADMIN_PASSWORD 原本沒有，已寫入環境檔（不印出內容）", file=sys.stderr)
    else:
        print("ADMIN_PASSWORD 已存在，不輪替", file=sys.stderr)
    print(f"htpasswd updated for user {user}", file=sys.stderr)
    return {"user": user, "generated_password": generated}


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="radio-timeline admin access files")
    sub = parser.add_subparsers(dest="cmd", required=True)
    render = sub.add_parser("render", help="print nginx allow lines for a CIDR list")
    render.add_argument("cidrs")
    prov = sub.add_parser("provision", help="update env, htpasswd, and the allow snippet")
    prov.add_argument("--env-file", required=True, type=Path)
    prov.add_argument("--htpasswd", required=True, type=Path)
    prov.add_argument("--allow-file", required=True, type=Path)
    prov.add_argument("--permit-default-route", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "render":
            for line in allow_directives(args.cidrs):
                print(line)
            return 0
        provision(
            args.env_file,
            args.htpasswd,
            args.allow_file,
            permit_default_route=args.permit_default_route,
        )
    except (ProvisionError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(cli())
