"""sync_apply.apply: v2 measure -> A9 decision -> backup -> byte patch -> meta merge (T16)."""
import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backup_tools
import run_cache
import sync_apply
from test_offset_v2 import make_music, make_video

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
SR = 16000
INI = b"[song]\r\nname = T\r\nartist = A\r\nsong_length = 60000\r\n"


def _wav(path, y):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())


def _mp4(path, wav=None, dur=5):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=64x64:r=10:d={dur}"]
    cmd += ["-i", str(wav), "-shortest", "-c:a", "aac"] if wav else ["-an"]
    subprocess.run(cmd + ["-c:v", "mpeg4", str(path)], check=True)


@pytest.fixture(scope="module")
def song():
    return make_music(1, dur=60.0)


def make_folder(tmp_path, song, lag_ms=1500, ini=INI, silent=False, name="Song"):
    f = tmp_path / name
    f.mkdir()
    _wav(f / "song.wav", song)
    (f / "song.ini").write_bytes(ini)
    if silent:
        _mp4(f / "video.mp4", None)
    else:
        _wav(f / "_v.wav", make_video(song, lag_ms))
        _mp4(f / "video.mp4", f / "_v.wav", dur=int(60 + abs(lag_ms) / 1000 + 2))
        (f / "_v.wav").unlink()
    return f


def ctx(tmp_path):
    return sync_apply.RunContext(backup=backup_tools.BackupSession(tmp_path / "backups", "t1"),
                                 cache=run_cache.CacheDirs(tmp_path / ".cache"))


def tree(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_writes_offset_patch_only_that_line_and_merges_meta(tmp_path, song):
    f = make_folder(tmp_path, song, 1500)
    (f / "video_meta.json").write_text(json.dumps({"url": "u", "chart_rename_old": "x"}), encoding="utf-8")
    video_before = (f / "video.mp4").read_bytes()
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert r["written"] and r["status"] == "written"
    ini = (f / "song.ini").read_bytes()
    assert abs(int(ini.split(b"video_start_time = ")[1].split(b"\r\n")[0]) - 1500) <= 40
    assert [x for x in ini.splitlines(True) if b"video_start_time" not in x] == INI.splitlines(True)
    assert (f / "video.mp4").read_bytes() == video_before
    meta = json.loads((f / "video_meta.json").read_text(encoding="utf-8"))
    assert meta["url"] == "u" and meta["chart_rename_old"] == "x"
    rec = meta["offset_v2"]
    assert rec["decision"] == "written" and rec["origin"] == "v2" and rec["agree"] is True
    assert {"offset_ms", "conf", "spread_ms", "flags", "method_b_ms"} <= set(rec)
    ops = backup_tools.read_manifest(tmp_path / "backups" / "t1")
    assert {o["path"] for o in ops if o["phase"] == "pre"} == {str(f / "song.ini"), str(f / "video_meta.json")}


def test_dry_run_zero_writes_but_returns_decision(tmp_path, song):
    f = make_folder(tmp_path, song, 1500)
    before = tree(f)
    c = ctx(tmp_path)
    r = sync_apply.apply(f, True, c)
    assert tree(f) == before
    assert not (tmp_path / "backups" / "t1" / "manifest.jsonl").exists()
    assert r["decision"].write is True and r["written"] is False and r["dry_run"]


def test_idempotent_second_run_agrees_existing(tmp_path, song):
    f = make_folder(tmp_path, song, 1500)
    c = ctx(tmp_path)
    sync_apply.apply(f, False, c)
    ini1 = (f / "song.ini").read_bytes()
    r2 = sync_apply.apply(f, False, c)
    assert r2["status"] == "agrees_existing" and not r2["written"]
    assert (f / "song.ini").read_bytes() == ini1


def test_existing_human_value_far_off_not_overwritten_unless_strong(tmp_path, song):
    # existing 0 treated as unset; existing 100 vs measured 1500 (>500 ms) needs cross-check etc.
    f = make_folder(tmp_path, song, 1500, ini=INI + b"video_start_time = 100\r\n")
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert r["existing_ms"] == 100
    meta = json.loads((f / "video_meta.json").read_text(encoding="utf-8"))
    assert meta["offset_v2"]["existing_ms"] == 100
    ini = (f / "song.ini").read_bytes()
    assert (b"video_start_time = 100" in ini) == (not r["written"])


def test_silent_video_no_write(tmp_path, song):
    f = make_folder(tmp_path, song, silent=True)
    ini = (f / "song.ini").read_bytes()
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert r["status"] == "silent_video" and not r["written"]
    assert (f / "song.ini").read_bytes() == ini
    meta = json.loads((f / "video_meta.json").read_text(encoding="utf-8"))
    assert meta["offset_v2"]["decision"] == "silent_video"


def test_non_utf8_ini_bytes_preserved(tmp_path, song):
    raw = b"[song]\r\nname = Caf\xe9\r\nartist = A\r\n"
    f = make_folder(tmp_path, song, 1500, ini=raw)
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert r["written"]
    assert b"name = Caf\xe9\r\n" in (f / "song.ini").read_bytes()


def test_no_video_or_ini_is_skipped(tmp_path, song):
    f = tmp_path / "empty"
    f.mkdir()
    assert sync_apply.apply(f, False, ctx(tmp_path))["status"] == "skipped"


def test_large_change_to_handset_value_is_held_but_v1_signature_value_is_replaced(tmp_path, song):
    # existing 5000 (round => hand-set) vs measured 1500: change 3500 ms -> held
    f = make_folder(tmp_path, song, 1500, ini=INI + b"video_start_time = 5000\r\n", name="HandSet")
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert not r["written"] and r["status"] == "held_handset_large_delta"
    assert b"video_start_time = 5000" in (f / "song.ini").read_bytes()
    # existing 6464 = 101*64 (v1 signature) -> replaced
    g = make_folder(tmp_path, song, 1500, ini=INI + b"video_start_time = 6464\r\n", name="V1Sig")
    r2 = sync_apply.apply(g, False, ctx(tmp_path))
    assert r2["written"] and b"video_start_time = 6464" not in (g / "song.ini").read_bytes()


def test_missing_reference_audio_is_reported_not_crash(tmp_path, song):
    f = make_folder(tmp_path, song, 1500, name="NoRef")
    (f / "song.wav").unlink()
    r = sync_apply.apply(f, True, ctx(tmp_path))
    assert r["status"] in ("no_reference_audio", "error") and not r["written"]


def test_resync_never_overwrites_a_hand_nudged_value(tmp_path, song):
    f = make_folder(tmp_path, song, 1500, ini=INI + b"video_start_time = 1700\r\n")
    (f / "video_meta.json").write_text(json.dumps({"manual_offset_ms": 1700}), encoding="utf-8")
    r = sync_apply.apply(f, False, ctx(tmp_path))
    assert not r["written"] and r["status"] == "held_manual"
    assert b"video_start_time = 1700" in (f / "song.ini").read_bytes()
