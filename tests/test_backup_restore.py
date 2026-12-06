"""Backup + restore round trip on real files in tmp_path (SPEC-video-sync D1-D3)."""

import io
import json
import os
from pathlib import Path

import pytest

import backup_tools as bt
import restore_backup as rb


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def lib(tmp_path):
    lib = tmp_path / "lib"
    a = lib / "A - One"
    b = lib / "B - Two"
    a.mkdir(parents=True)
    b.mkdir()
    (a / "song.ini").write_bytes(b"[song]\r\nname = One\r\nartist = A \xe9\xff\r\nvideo_start_time = 100\r\n")
    (a / "video.mp4").write_bytes(b"\x00video-bytes\x01" * 10)
    (b / "song.ini").write_bytes(b"[Song]\nname = Two\n")
    return lib


@pytest.fixture
def session(tmp_path):
    return bt.BackupSession(tmp_path / "backups", run_id="20261205-010101")


def test_patch_existing_line_only_changes_that_line(lib, session):
    ini = lib / "A - One" / "song.ini"
    before = ini.read_bytes()
    assert bt.write_video_start_time(ini, -250, session) == "ok"
    after = ini.read_bytes()
    assert after == before.replace(b"video_start_time = 100", b"video_start_time = -250")
    assert b"\xe9\xff" in after  # non-UTF-8 bytes preserved


def test_patch_inserts_after_header_with_files_line_ending(lib, session):
    ini = lib / "B - Two" / "song.ini"
    assert bt.write_video_start_time(ini, 42, session) == "ok"
    assert ini.read_bytes() == b"[Song]\nvideo_start_time = 42\nname = Two\n"
    crlf = lib / "c.ini"
    crlf.write_bytes(b"[song]\r\nname = x\r\n")
    bt.write_video_start_time(crlf, 7, session)
    assert crlf.read_bytes() == b"[song]\r\nvideo_start_time = 7\r\nname = x\r\n"


def test_patch_without_header_errors_and_leaves_file(lib, session):
    ini = lib / "x.ini"
    ini.write_bytes(b"name = x\n")
    with pytest.raises(bt.BackupError):
        bt.write_video_start_time(ini, 1, session)
    assert ini.read_bytes() == b"name = x\n"


def test_manifest_records_pre_and_post(lib, session):
    ini = lib / "A - One" / "song.ini"
    orig_sha = bt.sha256_file(ini)
    bt.write_video_start_time(ini, 5, session)
    recs = bt.read_manifest(session.run_dir)
    assert [r["phase"] for r in recs] == ["pre", "post"]
    pre, post = recs
    assert pre["action"] == "modify" and pre["sha256_before"] == orig_sha
    assert Path(pre["backup_path"]).is_file()
    assert bt.sha256_file(pre["backup_path"]) == orig_sha
    assert post["status"] == "ok" and post["sha256_after"] == bt.sha256_file(ini)
    rel = bt.rel_backup_path(ini)
    assert Path(pre["backup_path"]) == session.files_dir / rel


def test_guard_create_and_failed_post(lib, session):
    new = lib / "B - Two" / "video.mp4"
    with session.guard(new):
        new.write_bytes(b"new")
    with pytest.raises(RuntimeError):
        with session.guard(lib / "B - Two" / "song.ini"):
            raise RuntimeError("boom")
    recs = bt.read_manifest(session.run_dir)
    assert recs[0]["action"] == "create" and recs[0]["backup_path"] is None
    assert recs[3]["status"] == "failed"


def test_restore_round_trip(tmp_path, lib, session):
    snapshot = _tree(lib)
    ini_a = lib / "A - One" / "song.ini"
    ini_b = lib / "B - Two" / "song.ini"
    bt.write_video_start_time(ini_a, -999, session)
    bt.write_video_start_time(ini_b, 123, session)
    bt.write_video_start_time(ini_b, 456, session)  # same file twice
    new_vid = lib / "B - Two" / "video.mp4"
    session.write_bytes(new_vid, b"created by run")
    assert _tree(lib) != snapshot

    out = io.StringIO()
    # dry run changes nothing
    changed = _tree(lib)
    c = rb.restore(session.run_dir, apply=False, out=out)
    assert _tree(lib) == changed and c["conflicts"] == 0
    assert rb.main([str(session.run_dir)]) == 0

    assert rb.main([str(session.run_dir), "--apply"]) == 0
    assert _tree(lib) == snapshot  # byte identical, created file gone
    q = session.run_dir / "restore_quarantine" / bt.rel_backup_path(new_vid)
    assert q.read_bytes() == b"created by run"  # moved aside, not deleted
    assert (session.run_dir / "restore_log.jsonl").is_file()


def test_conflict_when_file_changed_after_run(lib, session, capsys):
    ini = lib / "A - One" / "song.ini"
    bt.write_video_start_time(ini, 1, session)
    ini.write_bytes(ini.read_bytes() + b"; user edit\r\n")
    edited = ini.read_bytes()
    assert rb.main([str(session.run_dir), "--apply"]) == 1
    assert ini.read_bytes() == edited  # skipped
    assert "CONFLICT" in capsys.readouterr().out
    assert rb.main([str(session.run_dir), "--apply", "--force"]) == 0
    assert b"video_start_time = 100" in ini.read_bytes()
    assert b"user edit" not in ini.read_bytes()


def test_created_file_changed_is_conflict(lib, session):
    new = lib / "B - Two" / "video.mp4"
    session.write_bytes(new, b"v1")
    new.write_bytes(b"v2 changed later")
    assert rb.main([str(session.run_dir), "--apply"]) == 1
    assert new.exists()
    assert rb.main([str(session.run_dir), "--apply", "--force"]) == 0
    assert not new.exists()


def test_only_glob_limits_scope(lib, session):
    a = lib / "A - One" / "song.ini"
    b = lib / "B - Two" / "song.ini"
    bt.write_video_start_time(a, 1, session)
    bt.write_video_start_time(b, 2, session)
    a_after, b_before = a.read_bytes(), b.read_bytes()
    assert rb.main([str(session.run_dir), "--apply", "--only", "*A - One*"]) == 0
    assert a.read_bytes() != a_after
    assert b.read_bytes() == b_before  # untouched


def test_corrupt_backup_detected(lib, session):
    ini = lib / "A - One" / "song.ini"
    bt.write_video_start_time(ini, 1, session)
    pre = bt.read_manifest(session.run_dir)[0]
    Path(pre["backup_path"]).write_bytes(b"tampered")
    patched = ini.read_bytes()
    assert rb.main([str(session.run_dir), "--apply"]) == 1
    assert ini.read_bytes() == patched


def test_op_without_post_record_is_restored(lib, session):
    ini = lib / "A - One" / "song.ini"
    original = ini.read_bytes()
    op = session.begin(ini)  # crash after backup, mid-write
    ini.write_bytes(b"[song]\r\ntorn")
    assert rb.main([str(session.run_dir), "--apply"]) == 0
    assert ini.read_bytes() == original
    assert op == 1


def test_session_resumes_op_ids(lib, tmp_path):
    s1 = bt.BackupSession(tmp_path / "b", run_id="r")
    s1.write_bytes(lib / "n1", b"1")
    s2 = bt.BackupSession(tmp_path / "b", run_id="r")
    assert s2.begin(lib / "n2") == 2


def test_torn_manifest_line_ignored(session):
    session.write_bytes(session.run_dir.parent / "x.bin", b"1")
    with open(session.manifest_path, "ab") as f:
        f.write(b'{"op_id": 9, "pha')
    assert len(bt.read_manifest(session.run_dir)) == 2
