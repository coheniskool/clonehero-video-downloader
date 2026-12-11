import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import backup_tools
import restore_backup
import review_offsets

INI = b"[song]\r\nname = T\r\nvideo_start_time = -1000\r\n"


@pytest.mark.parametrize("command,expected", [("+", 100), ("-", -100), ("+250", 250), ("- 40", -40),
                                              ("++", None), ("y", None), ("+abc", None)])
def test_nudge_step(command, expected):
    assert review_offsets.nudge_step(command) == expected


def test_save_writes_marks_manual_and_restores(tmp_path):
    folder = tmp_path / "Song"
    folder.mkdir()
    (folder / "song.ini").write_bytes(INI)
    (folder / "video_meta.json").write_text(json.dumps({"url": "u"}), encoding="utf-8")
    session = backup_tools.BackupSession(tmp_path / "backups", "r1")

    review_offsets.save_offset(folder, -900, session)

    assert (folder / "song.ini").read_bytes() == INI.replace(b"-1000", b"-900")
    meta = json.loads((folder / "video_meta.json").read_text(encoding="utf-8"))
    assert meta == {"url": "u", "manual_offset_ms": -900}
    assert restore_backup.main([str(session.run_dir), "--apply"]) == 0
    assert (folder / "song.ini").read_bytes() == INI


def test_load_held_takes_computed_offset(tmp_path, monkeypatch):
    folder = tmp_path / "Held Song"
    folder.mkdir()
    (folder / "video_meta.json").write_text(json.dumps({"offset_v2": {"offset_ms": 1234.6}}), encoding="utf-8")
    events = tmp_path / "events.jsonl"
    rows = [{"folder": str(folder), "status": "held_handset_large_delta", "before": 4000, "after": None},
            {"folder": str(tmp_path / "Written"), "status": "written", "before": 0, "after": 5}]
    events.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(review_offsets, "EVENTS", events)

    assert [(r["after"], r["held"]) for r in review_offsets.load_held([])] == [(1235, True)]
    assert review_offsets.load_held(["nomatch"]) == []


@pytest.mark.parametrize("keys,writes,line", [(["y"], [500], "good,100,500,F"),
                                              (["n"], [], "bad,100,500,F"),
                                              (["+", "y"], [600], "good,100,600,F"),
                                              (["s"], [], None)])
def test_held_keys(tmp_path, monkeypatch, keys, writes, line):
    saves, feed = [], iter(keys)
    monkeypatch.setattr("builtins.input", lambda prompt: next(feed))
    monkeypatch.setattr(review_offsets, "RESULTS", tmp_path / "r.csv")

    class Backups:
        def save(self, folder, value):
            saves.append(value)
            return "run"

    class Previews:
        def show(self, offset, game=False):
            pass

    row = {"folder": "F", "before": 100, "held": True}
    review_offsets._key_loop(row, 500, 100, 100, Previews(), Backups())

    assert saves == writes
    results = tmp_path / "r.csv"
    assert (results.read_text(encoding="utf-8").splitlines()[1] if results.exists() else None) == line
