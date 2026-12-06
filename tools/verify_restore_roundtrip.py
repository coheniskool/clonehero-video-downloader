"""Backup -> write -> restore round trip on copies of real song folders (SPEC-video-sync D2/D3).

The real folders are only READ: each folder's song.ini and video_meta.json are copied into a scratch
mirror, the write path (backup_tools.write_video_start_time + merged video_meta.json) runs on the copies,
then restore_backup.restore() runs and every copied file must be byte-identical to its pre-write state.
The real folders are hashed before and after to prove they were untouched.  Nothing is deleted.

Usage: python tools/verify_restore_roundtrip.py FOLDER FOLDER FOLDER [--scratch DIR]
"""
from __future__ import annotations

import argparse
import io
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backup_tools  # noqa: E402
import restore_backup  # noqa: E402
import run_cache  # noqa: E402
import sync_apply  # noqa: E402

WATCH = ("song.ini", "video_meta.json")


def snapshot(base: Path) -> dict:
    return {str(p.relative_to(base)): backup_tools.sha256_file(p) for p in sorted(base.rglob("*")) if p.is_file()}


def real_state(folders):
    out = {}
    for f in folders:
        for name in WATCH:
            p = Path(f) / name
            if p.is_file():
                out[str(p)] = backup_tools.sha256_file(p)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folders", nargs=3)
    ap.add_argument("--scratch")
    a = ap.parse_args(argv)
    for f in a.folders:
        if not (Path(f) / "song.ini").is_file():
            print(f"ERROR: no song.ini in {f}", file=sys.stderr)
            return 2
    scratch = Path(a.scratch) if a.scratch else Path(tempfile.mkdtemp(prefix="ch_roundtrip_"))
    scratch.mkdir(parents=True, exist_ok=True)
    before_real = real_state(a.folders)
    mirror = scratch / "mirror"
    for i, f in enumerate(a.folders):
        d = mirror / f"{i}_{Path(f).name}"
        d.mkdir(parents=True, exist_ok=True)
        for name in WATCH:
            if (Path(f) / name).is_file():
                shutil.copy2(Path(f) / name, d / name)
    pre = snapshot(mirror)

    session = backup_tools.BackupSession(scratch / "backups", "roundtrip")
    for d in sorted(p for p in mirror.iterdir() if p.is_dir()):
        ini = d / "song.ini"
        old = sync_apply.read_existing_offset(ini)
        if backup_tools.write_video_start_time(ini, (old or 0) + 1234, session) != "ok":
            print(f"FAIL: write failed for {ini}")
            return 1
        sync_apply.merge_meta(d, {"offset_v2": {"roundtrip_test": True}}, session)
    changed = snapshot(mirror)
    if changed == pre:
        print("FAIL: write phase changed nothing")
        return 1

    buf = io.StringIO()
    counts = restore_backup.restore(session.run_dir, apply=True, out=buf)
    print(buf.getvalue(), end="")
    post = snapshot(mirror)
    # video_meta.json files that did not exist are quarantined by restore, so they vanish from the mirror
    ok = post == pre and not counts["conflicts"] and not counts["errors"]
    real_ok = real_state(a.folders) == before_real
    print(f"mirror byte-identical after restore: {ok}; real folders untouched: {real_ok}; scratch: {scratch}")
    return 0 if ok and real_ok else 1


if __name__ == "__main__":
    sys.exit(main())
