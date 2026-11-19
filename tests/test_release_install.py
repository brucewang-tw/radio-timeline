"""T-064 發行包內容；T-066 模型缺失或損壞時 install 結束碼 4。"""

import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run(args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)


def test_T064_release_with_and_without_model(tmp_path: Path) -> None:
    out = tmp_path / "dist"
    base = run(["bash", "deploy/build_release.sh", "--output", str(out)])
    assert base.returncode == 0, base.stderr
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    archive = out / f"radio-timeline-{version}.tar.gz"
    assert archive.is_file()
    assert not (out / f"radio-timeline-{version}-offline.tar.gz").exists()
    prefix = f"radio-timeline-{version}/"
    with tarfile.open(archive) as tar:
        names = set(tar.getnames())
    for rel in (
        "VERSION",
        "CHANGELOG.md",
        "uv.lock",
        "deploy/install.sh",
        "deploy/build_release.sh",
        "deploy/selftest_stt.sh",
        "deploy/stt-selftest.mp3",
        "web/.next/BUILD_ID",
    ):
        assert prefix + rel in names
    assert not any("/models/" in name for name in names)

    model = tmp_path / "fake-model"
    model.mkdir()
    (model / "model.bin").write_bytes(b"weights")
    env = os.environ.copy()
    env["RADIO_MODEL_SRC"] = str(model)
    offline = run(
        ["bash", "deploy/build_release.sh", "--with-model", "--output", str(out)],
        env=env,
    )
    assert offline.returncode == 0, offline.stderr
    off = out / f"radio-timeline-{version}-offline.tar.gz"
    with tarfile.open(off) as tar:
        off_names = set(tar.getnames())
    assert prefix + "models/faster-whisper-small/model.bin" in off_names
    assert prefix + "deploy/stt-selftest.mp3" in off_names
    assert prefix + "VERSION" in off_names


def _model_only(tmp_path: Path, source: Path, download: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update({
        "RADIO_INSTALL_MODEL_ONLY": "1",
        "RADIO_INSTALL_SOURCE": str(source),
        "RADIO_MODEL_DOWNLOAD": download,
        "MODEL_DIR": str(tmp_path / "models"),
        "TRANSCRIBE_MODEL": "small",
        "TRANSCRIBE_MODEL_PATH": "",
    })
    return run(["bash", "deploy/install.sh", "--mode", "test"], env=env)


def test_T066_missing_model_exits_4(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    proc = _model_only(tmp_path, source, "fail")
    text = proc.stdout + proc.stderr
    assert proc.returncode == 4
    assert "模型缺失或損壞" in text
    assert "沒有離線模型" in text
    assert "install done" not in text


def test_T066_corrupt_bundle_exits_4(tmp_path: Path) -> None:
    source = tmp_path / "src"
    bundle = source / "models" / "faster-whisper-small"
    bundle.mkdir(parents=True)
    (bundle / "config.json").write_text("{}\n", encoding="utf-8")
    proc = _model_only(tmp_path, source, "auto")
    text = proc.stdout + proc.stderr
    assert proc.returncode == 4
    assert "模型缺失或損壞" in text
    assert "發行包內的模型" in text
    assert "install done" not in text
    assert not (tmp_path / "models" / "faster-whisper-small" / "model.bin").exists()


def test_place_keeps_external_source_and_folds_flat_tree(tmp_path: Path) -> None:
    flat = tmp_path / "flat"
    (flat / "deploy").mkdir(parents=True)
    (flat / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    (flat / "deploy" / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (flat / "KEEP.txt").write_text("keep\n", encoding="utf-8")
    env = os.environ.copy()
    env.update({
        "RADIO_INSTALL_PLACE_ONLY": "1",
        "RADIO_INSTALL_SOURCE": str(flat),
        "RADIO_APP_ROOT": str(flat),
    })
    proc = run(["bash", "deploy/install.sh", "--mode", "test"], env=env)
    assert proc.returncode == 0, proc.stderr
    release = flat / "releases" / "0.9.0"
    assert (release / "KEEP.txt").read_text(encoding="utf-8") == "keep\n"
    assert (flat / "KEEP.txt").read_text(encoding="utf-8") == "keep\n"
    assert not (release / "releases").exists()
    assert not (flat / "current").exists()
    assert f"deploy={release / 'deploy'}" in proc.stdout
    assert "current_switched=0" in proc.stdout
    assert "flat_cleanup=1" in proc.stdout

    source = tmp_path / "src"
    (source / "deploy").mkdir(parents=True)
    (source / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    (source / "deploy" / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (source / "KEEP.txt").write_text("src\n", encoding="utf-8")
    app = tmp_path / "opt"
    env["RADIO_INSTALL_SOURCE"] = str(source)
    env["RADIO_APP_ROOT"] = str(app)
    proc = run(["bash", "deploy/install.sh"], env=env)
    assert proc.returncode == 0, proc.stderr
    assert (source / "KEEP.txt").read_text(encoding="utf-8") == "src\n"
    assert (app / "releases" / "0.9.0" / "KEEP.txt").read_text(encoding="utf-8") == "src\n"
    assert not (app / "current").exists()
    assert f"deploy={app / 'releases' / '0.9.0' / 'deploy'}" in proc.stdout
    assert "flat_cleanup=0" in proc.stdout

    clone = tmp_path / "clone"
    (clone / "deploy").mkdir(parents=True)
    (clone / ".git").mkdir()
    (clone / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    (clone / "deploy" / "install.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    (clone / "KEEP.txt").write_text("clone\n", encoding="utf-8")
    env["RADIO_INSTALL_SOURCE"] = str(clone)
    env["RADIO_APP_ROOT"] = str(clone)
    proc = run(["bash", "deploy/install.sh"], env=env)
    assert proc.returncode == 0, proc.stderr
    assert (clone / "KEEP.txt").read_text(encoding="utf-8") == "clone\n"
    assert (clone / ".git").is_dir()
    assert (clone / "releases" / "0.9.0" / "KEEP.txt").read_text(encoding="utf-8") == "clone\n"
    assert not (clone / "releases" / "0.9.0" / ".git").exists()
    assert not (clone / "current").exists()
    assert "flat_cleanup=0" in proc.stdout


def test_flat_archive_uses_release_deploy_after_place(tmp_path: Path) -> None:
    """扁平 git archive 從自己的 install.sh 跑，place 之後改用 release 裡的腳本。"""
    flat = tmp_path / "opt" / "radio-timeline"
    (flat / "deploy").mkdir(parents=True)
    shutil.copy(ROOT / "deploy" / "install.sh", flat / "deploy" / "install.sh")
    shutil.copy(ROOT / "deploy" / "model_setup.py", flat / "deploy" / "model_setup.py")
    (flat / "VERSION").write_text("0.9.0\n", encoding="utf-8")
    (flat / "KEEP.txt").write_text("archive\n", encoding="utf-8")
    envf = tmp_path / "env"
    envf.write_text("ADMIN_PASSWORD=keep-secret\n", encoding="utf-8")
    env = os.environ.copy()
    env.update({
        "RADIO_INSTALL_PLACE_ONLY": "1",
        "RADIO_APP_ROOT": str(flat),
        "RADIO_ENV_FILE": str(envf),
    })
    env.pop("RADIO_INSTALL_SOURCE", None)
    proc = subprocess.run(
        ["bash", str(flat / "deploy" / "install.sh"), "--mode", "test"],
        cwd=flat, env=env, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    release = flat / "releases" / "0.9.0"
    text = proc.stdout
    assert f"deploy={release / 'deploy'}" in text
    assert f"source={release}" in text
    assert "followed_deploy=1" in text
    assert "current_switched=0" in text
    assert "flat_cleanup=1" in text
    assert (flat / "KEEP.txt").read_text(encoding="utf-8") == "archive\n"
    assert (flat / "deploy" / "model_setup.py").is_file()
    assert (release / "deploy" / "model_setup.py").is_file()
    assert not (flat / "current").exists()
    saved = envf.read_text(encoding="utf-8")
    assert "ADMIN_PASSWORD=keep-secret" in saved
    assert "RADIO_MODE=test" in saved


def test_upsert_does_not_replace_secrets(tmp_path: Path) -> None:
    envf = tmp_path / "env"
    envf.write_text(
        "ADMIN_PASSWORD=keep-me\n"
        "DATABASE_URL=postgresql+psycopg://radio:secret@127.0.0.1:5432/radio_timeline\n"
        "RADIO_MODE=prod\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [
            "python3", "deploy/model_setup.py", "upsert-env", "--file", str(envf),
            "--set", "RADIO_MODE=test", "--set", "ADMIN_PASSWORD=new",
            "--set", "MODEL_DIR=/var/lib/radio-timeline/models",
            "--set", "TRANSCRIBE_MODEL_PATH=",
        ],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    text = envf.read_text(encoding="utf-8")
    assert "ADMIN_PASSWORD=keep-me" in text
    assert "ADMIN_PASSWORD=new" not in text
    assert "secret" in text
    assert "RADIO_MODE=prod\n" in text
    assert "MODEL_DIR=/var/lib/radio-timeline/models" in text
    assert "TRANSCRIBE_MODEL_PATH=\n" in text


def test_write_if_blank_keeps_existing_model_path(tmp_path: Path) -> None:
    envf = tmp_path / "env"
    envf.write_text("TRANSCRIBE_MODEL_PATH=/already/set\n", encoding="utf-8")
    proc = subprocess.run(
        [
            "python3", "deploy/model_setup.py", "write-if-blank",
            "--file", str(envf), "--key", "TRANSCRIBE_MODEL_PATH", "--value", "/new",
        ],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert envf.read_text(encoding="utf-8") == "TRANSCRIBE_MODEL_PATH=/already/set\n"


def test_prepare_copies_valid_bundle(tmp_path: Path) -> None:
    source = tmp_path / "src"
    bundle = source / "models" / "faster-whisper-small"
    bundle.mkdir(parents=True)
    (bundle / "model.bin").write_bytes(b"ok")
    dest_root = tmp_path / "models"
    proc = subprocess.run(
        [
            "python3", "deploy/model_setup.py", "prepare",
            "--source", str(source), "--model-dir", str(dest_root),
            "--model", "small", "--configured-path", "", "--download", "fail",
        ],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    copied = dest_root / "faster-whisper-small" / "model.bin"
    assert copied.read_bytes() == b"ok"
    assert proc.stdout.strip() == str(dest_root / "faster-whisper-small")
    assert "install done" not in proc.stdout


def test_selftest_corrupt_model_exits_4(tmp_path: Path) -> None:
    python = ROOT / ".venv" / "bin" / "python"
    if not python.is_file():
        pytest.skip("專案 .venv 不在，略過會載入 faster-whisper 的自檢")
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "model.bin").write_bytes(b"not-a-model")
    env = os.environ.copy()
    env["TRANSCRIBE_MODEL_PATH"] = str(bad)
    env["RADIO_PYTHON"] = str(python)
    env["RADIO_ENV_FILE"] = str(tmp_path / "no-such-env")
    proc = run(["bash", "deploy/selftest_stt.sh"], env=env)
    text = proc.stdout + proc.stderr
    assert proc.returncode == 4
    assert "自檢失敗" in text
    assert "自檢通過" not in text
