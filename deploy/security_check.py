"""TK-52：正式模式拒絕弱密碼與對全世界開放的管理端來源。

結束碼 3 是安全政策。TLS_MODE=letsencrypt 或其他無法安裝的模式結束碼 1。
不印出密碼。
"""

from __future__ import annotations

import argparse
import ipaddress
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEAK_FILE = ROOT / "weak_passwords.txt"


def load_weak() -> set[str]:
    words: set[str] = set()
    for line in WEAK_FILE.read_text(encoding="utf-8").splitlines():
        word = line.strip()
        if word and not word.startswith("#"):
            words.add(word.casefold())
    return words


def parse_env(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
            raw = raw[1:-1]
        values[key] = raw
    return values


def wide_cidrs(raw: str) -> list[str]:
    found: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if "/" not in part:
            continue
        try:
            net = ipaddress.ip_network(part, strict=False)
        except ValueError:
            continue
        if net.prefixlen == 0:
            rendered = str(net)
            if rendered not in found:
                found.append(rendered)
    return found


def password_problems(user: str, password: str, weak: set[str]) -> list[str]:
    problems: list[str] = []
    if password and user and password.casefold() == user.casefold():
        problems.append("管理密碼與帳號相同")
    if password and len(password) < 12:
        problems.append("管理密碼少於 12 個字元")
    if password and password.casefold() in weak:
        problems.append("管理密碼在常見弱密碼清單")
    return problems


def htpasswd_matches_weak(path: Path, user: str, weak: set[str]) -> bool:
    if not path.is_file() or not user or shutil.which("htpasswd") is None:
        return False
    for candidate in sorted(weak):
        proc = subprocess.run(
            ["htpasswd", "-vb", str(path), user, candidate],
            check=False,
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return True
    return False


def tls_problem(values: dict[str, str]) -> str | None:
    mode = values.get("TLS_MODE", "").strip() or "none"
    if mode in {"none", "selfsigned"}:
        return None
    if mode == "letsencrypt":
        return "TLS_MODE=letsencrypt 尚未支援。"
    if mode == "custom":
        cert = values.get("TLS_CERT_PATH", "").strip()
        key = values.get("TLS_KEY_PATH", "").strip()
        if not cert or not key:
            return "TLS_MODE=custom 需要 TLS_CERT_PATH 與 TLS_KEY_PATH。"
        if not Path(cert).is_file() or not Path(key).is_file():
            return "TLS_MODE=custom 的憑證或金鑰檔不存在。"
        return None
    return f"TLS_MODE={mode} 無法辨識。"


def resolve_mode(values: dict[str, str], mode_arg: str) -> tuple[str, str | None]:
    """回傳實際生效的模式。明確 --mode 與環境檔衝突時不選邊、不降級。"""
    existing = values.get("RADIO_MODE", "").strip()
    requested = mode_arg.strip()
    if requested and existing and requested != existing:
        message = (
            f"--mode {requested} 與環境檔 RADIO_MODE={existing} 不同，已停止，沒有改動。"
            "請修改環境檔的 RADIO_MODE，或不帶 --mode 以沿用環境檔。"
            "不會自動覆寫 RADIO_MODE。"
        )
        return "", message
    if existing:
        return existing, None
    return requested or "test", None


def evaluate(
    values: dict[str, str],
    mode_arg: str,
    weak: set[str],
    htpasswd: Path | None = None,
) -> tuple[int, list[str]]:
    mode, conflict = resolve_mode(values, mode_arg)
    if conflict:
        return 1, [conflict]
    user = values.get("ADMIN_USER", "").strip() or "admin"
    password = values.get("ADMIN_PASSWORD", "")
    problems = password_problems(user, password, weak)
    if not password and htpasswd is not None and htpasswd_matches_weak(htpasswd, user, weak):
        problems.append("現有 htpasswd 對上常見弱密碼")
    for cidr in wide_cidrs(values.get("ADMIN_ALLOW_CIDRS", "")):
        problems.append(f"ADMIN_ALLOW_CIDRS 含 {cidr}")
    tls = tls_problem(values)
    lines: list[str] = []
    code = 0
    if problems and mode == "prod":
        lines.extend(f"正式模式拒絕安裝：{item}。" for item in problems)
        code = 3
    elif problems and mode == "test":
        lines.extend(f"警告：{item}。test 模式仍繼續，正式模式會拒絕。" for item in problems)
    elif problems:
        lines.append(f"RADIO_MODE={mode} 無法辨識。")
        code = 1
    if tls:
        lines.append(tls)
        if code == 0:
            code = 1
    return code, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="檢查管理密碼、來源網段與 TLS 模式")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--mode", default="")
    parser.add_argument("--htpasswd", type=Path)
    args = parser.parse_args(argv)
    if not args.env_file.is_file():
        print("找不到環境檔，無法做安全檢查。", file=sys.stderr)
        return 1
    values = parse_env(args.env_file.read_text(encoding="utf-8"))
    code, lines = evaluate(values, args.mode, load_weak(), args.htpasswd)
    for line in lines:
        print(line, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
