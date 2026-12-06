"""tools/run_library.py orchestrator on a fixture library in tmp_path (SPEC-video-sync T17)."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

import backup_tools
import restore_backup
import run_cache
import sync_apply

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_library_under_test", ROOT / "tools" / "run_library.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

INI = "[song]\nname = Song {n}\nartist = Artist\nsong_length = 200000\n{extra}"


def _song(root, name, n, video=None, extra=""):
    d = root / name
    d.mkdir(parents=True)
    (d / "song.ini").write_bytes(INI.format(n=n, extra=extra).encode())
    (d / "song.ogg").write_bytes(b"ogg" + bytes([n]))
    if video:
        (d / video).write_bytes(b"vid" + bytes([n]))
    return d


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "lib" / "Songs"
    _song(root, "Artist - A", 1, "video.mp4", "video_start_time = 100\n")
    _song(root, "Artist - Silent", 2, "video.mp4")
    _song(root, "Artist - Dup [dup1]", 3, "video.mp4")
    _song(root / "_needs_review", "Artist - Review", 4, "video.mp4")
    _song(root, "Artist - New1", 5)
    _song(root, "Artist - New2", 6)
    return root


def tree_hash(root):
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        h.update(str(p.relative_to(root)).encode())
        if p.is_file():
            h.update(p.read_bytes())
    return h.hexdigest()


@pytest.fixture
def mocks(monkeypatch):
    monkeypatch.setattr(rl, "_has_audio", lambda v: "Silent" not in str(v))
    monkeypatch.setattr(rl, "_probe_duration", lambda p: 200.0)
    monkeypatch.setattr(rl, "_fingerprint", lambda *a, **k: {"verdict": "match", "sim": 0.9, "lag_s": 0.0})
    ok = {"status": "ok", "offset_ms": 400.0, "confidence": 0.95, "spread_ms": 2.0, "flags": []}
    monkeypatch.setattr(sync_apply, "_measure", lambda audio, video, ctx: (dict(ok), {"status": "ok", "offset_ms": 401.0}))
    calls = {"search": [], "download": []}

    def search(q, artist, title, folder):
        calls["search"].append(str(folder))
        return [{"url": f"https://y/{Path(folder).name}", "title": f"{artist} - {title} (Official Video)",
                 "channel": artist, "duration": 200, "view_count": 10, "description": ""}]

    def download(url, dest):
        calls["download"].append(url)
        dest.mkdir(parents=True, exist_ok=True)
        f = dest / "video.mp4"
        f.write_bytes(b"downloaded " + url.encode())
        return f

    return calls, search, download


def args(tmp_path, lib, *extra):
    return ["--roots", str(lib), "--runs-root", str(tmp_path / "runs"), "--cache-root", str(tmp_path / "cache"),
            "--backup-root", str(tmp_path / "backups"), "--search-delay", "0", "--run-id", "t1", *extra]


def records(tmp_path, name="plan.jsonl"):
    return [json.loads(x) for x in (tmp_path / "runs" / "t1" / name).read_text().splitlines()]


def test_dry_run_zero_writes_and_plan(tmp_path, lib, mocks):
    calls, search, download = mocks
    before = tree_hash(lib.parent)
    assert rl.main(args(tmp_path, lib), search_fn=search, download_fn=download) == 0
    assert tree_hash(lib.parent) == before
    assert not (tmp_path / "backups").exists() and calls["download"] == []
    plan = records(tmp_path)
    by = {(Path(r["folder"]).name, r["phase"]): r for r in plan}
    assert by[("Artist - A", "resync")]["status"] == "would_write"
    assert (by[("Artist - A", "resync")]["before"], by[("Artist - A", "resync")]["after"]) == (100, 400)
    assert by[("Artist - Silent", "resync")]["status"] == "silent_video"
    assert by[("Artist - New1", "download")]["status"] == "would_download"
    names = {Path(r["folder"]).name for r in plan}
    assert not any("dup1" in n or "Review" in n for n in names)
    assert (tmp_path / "runs" / "t1" / "summary.md").is_file()
    assert (tmp_path / "runs" / "t1" / "screen_report.csv").is_file()


def test_apply_backs_up_then_restore_is_byte_identical(tmp_path, lib, mocks):
    calls, search, download = mocks
    before = tree_hash(lib.parent)
    assert rl.main(args(tmp_path, lib, "--apply", "--cap", "2"), search_fn=search, download_fn=download) == 0
    assert tree_hash(lib.parent) != before
    assert b"video_start_time = 400" in (lib / "Artist - A" / "song.ini").read_bytes()
    assert (lib / "Artist - New1" / "video.mp4").is_file()
    run_dir = tmp_path / "backups" / "t1"
    pre = [r for r in backup_tools.read_manifest(run_dir) if r["phase"] == "pre"]
    assert pre and all(r["action"] in ("modify", "create") for r in pre)
    assert (lib / "Artist - Silent" / "video_meta.json").exists() is False
    counts = restore_backup.restore(run_dir, apply=True, out=open(tmp_path / "restore.out", "w"))
    assert counts["conflicts"] == 0 and counts["errors"] == 0
    assert tree_hash(lib.parent) == before


def test_budget_respected(tmp_path, lib, mocks):
    calls, search, download = mocks
    rl.main(args(tmp_path, lib, "--apply", "--phase", "download", "--cap", "1"), search_fn=search, download_fn=download)
    assert len(calls["download"]) == 1
    budget = run_cache.read_json(Path(__import__("os").environ["CH_DOWNLOAD_BUDGET_PATH"]))
    assert budget["used"] == 1
    statuses = {r["status"] for r in records(tmp_path)}
    assert {"downloaded", "budget_exhausted"} <= statuses
    # second run: already-attempted folder is not retried, exhausted budget refuses
    rl.main(args(tmp_path, lib, "--apply", "--phase", "download", "--run-id", "t2"), search_fn=search, download_fn=download)
    assert len(calls["download"]) == 1


def test_cap_never_exceeds_hard_cap(tmp_path, lib, mocks):
    calls, search, download = mocks
    assert rl.main(args(tmp_path, lib, "--apply", "--phase", "download", "--cap", "51"),
                   search_fn=search, download_fn=download) == 2
    assert calls["download"] == [] and calls["search"] == []


@pytest.mark.parametrize("where", ["repo", "cache", "library"])
def test_refuses_backup_root_inside_forbidden_dirs(tmp_path, lib, where, capsys):
    bad = {"repo": ROOT / "backups_x", "cache": tmp_path / "cache" / "b", "library": lib / "backups"}[where]
    a = ["--roots", str(lib), "--runs-root", str(tmp_path / "runs"), "--cache-root", str(tmp_path / "cache"),
         "--backup-root", str(bad), "--apply"]
    assert rl.main(a) == 2
    assert "refusing to start" in capsys.readouterr().err
    assert not bad.exists() and not (tmp_path / "runs").exists()


def test_default_backup_root_is_m_drive():
    assert rl.DEFAULT_BACKUP_ROOT == r"M:\_ch_sync_backups"
    assert rl.check_backup_root(rl.DEFAULT_BACKUP_ROOT, rl.DEFAULT_ROOTS, ROOT / ".cache") is None


def test_only_and_limit(tmp_path, lib, mocks):
    calls, search, download = mocks
    rl.main(args(tmp_path, lib, "--only", "*New2", "--phase", "download"), search_fn=search, download_fn=download)
    assert [Path(r["folder"]).name for r in records(tmp_path)] == ["Artist - New2"]


def test_verify_restore_roundtrip_tool(tmp_path, lib):
    spec = importlib.util.spec_from_file_location("vrr", ROOT / "tools" / "verify_restore_roundtrip.py")
    vrr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vrr)
    folders = [str(lib / n) for n in ("Artist - A", "Artist - Silent", "Artist - New1")]
    before = tree_hash(lib.parent)
    assert vrr.main([*folders, "--scratch", str(tmp_path / "scratch")]) == 0
    assert tree_hash(lib.parent) == before
