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
