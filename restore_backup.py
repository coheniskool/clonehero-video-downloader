"""Restore a library to its pre-run state from a backup run dir (SPEC D3).

    python restore_backup.py <run_dir> [--apply] [--only GLOB] [--force]

Dry-run by default.  Operations are replayed in reverse op_id order.  Files
created by the run are moved to ``<run_dir>/restore_quarantine`` (never
deleted).
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import sys
import time
from pathlib import Path

from backup_tools import read_manifest, rel_backup_path, sha256_file


def _collect_ops(run_dir: Path) -> list[dict]:
    ops: dict[int, dict] = {}
    for rec in read_manifest(run_dir):
        oid = int(rec["op_id"])
        if rec.get("phase") == "pre":
            ops[oid] = {"pre": rec, "post": None}
        elif rec.get("phase") == "post" and oid in ops:
            ops[oid]["post"] = rec
    return [ops[k] for k in sorted(ops, reverse=True)]


def _matches(path: str, pattern: str | None) -> bool:
    if not pattern:
        return True
    p = path.replace("\\", "/").lower()
    return fnmatch.fnmatch(p, pattern.replace("\\", "/").lower())


def _quarantine_dest(run_dir: Path, path: str, op_id) -> Path:
    dest = run_dir / "restore_quarantine" / rel_backup_path(path)
    if dest.exists():
        dest = dest.with_name(f"{dest.name}.op{op_id}")
    return dest


def _plan(op: dict, force: bool, state: dict) -> tuple[str, str]:
    """Return (action, detail); action in restore|quarantine|skip|conflict|error."""
    pre, post = op["pre"], op["post"]
    path = pre["path"]
    # ``state`` tracks the virtual content of paths already planned earlier in
    # this replay, so a dry run matches what --apply would see when one file
    # was touched by several ops.
    if path not in state:
        state[path] = sha256_file(path) if os.path.isfile(path) else None
    cur = state[path]
    exists = cur is not None
    completed = post is not None and post.get("status") == "ok"
    after = post.get("sha256_after") if post else None

    if pre["action"] == "create":
        if not exists:
            return "skip", "already absent"
        if completed and cur != after and not force:
            return "conflict", "created file changed after run"
        return "quarantine", ""

    before = pre["sha256_before"]
    bpath = pre.get("backup_path")
    if not bpath or not os.path.isfile(bpath):
        return "error", "backup file missing"
    if sha256_file(bpath) != before:
        return "error", "backup hash mismatch"
    if cur == before:
        return "skip", "already original"
    if completed and exists and cur != after and not force:
        return "conflict", "file changed after run"
    if post is None and exists and not force:
        # run died mid-write: unknown state, restore (differs from original)
        return "restore", "no post record"
    return "restore", ""


def _do_restore(pre: dict) -> None:
    path = Path(pre["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".restore{os.getpid()}")
    try:
        shutil.copy2(pre["backup_path"], tmp)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    if sha256_file(path) != pre["sha256_before"]:
        raise RuntimeError("hash mismatch after restore")


def restore(run_dir, apply: bool = False, only: str | None = None,
            force: bool = False, out=None) -> dict:
    run_dir = Path(run_dir)
    out = out or sys.stdout
    counts = {"restored": 0, "quarantined": 0, "skipped": 0,
              "conflicts": 0, "errors": 0}
    log = []
    state: dict = {}
    for op in _collect_ops(run_dir):
        pre = op["pre"]
        path = pre["path"]
        if not _matches(path, only):
            continue
        action, detail = _plan(op, force, state)
        if action == "restore":
            state[path] = pre["sha256_before"]
        elif action == "quarantine":
            state[path] = None
        result = action
        if apply and action in ("restore", "quarantine"):
            try:
                if action == "restore":
                    _do_restore(pre)
                else:
                    dest = _quarantine_dest(run_dir, path, pre["op_id"])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(path, dest)
                    detail = str(dest)
            except Exception as e:  # noqa: BLE001
                result, detail = "error", str(e)
        key = {"restore": "restored", "quarantine": "quarantined",
               "skip": "skipped", "conflict": "conflicts",
               "error": "errors"}[result]
        counts[key] += 1
        verb = "would " if not apply and action in ("restore", "quarantine") else ""
        print(f"{verb}{result.upper()}: {path}" + (f" ({detail})" if detail else ""),
              file=out)
        log.append({"ts": time.time(), "op_id": pre["op_id"], "path": path,
                    "result": result, "detail": detail, "applied": apply})
    if apply:
        with open(run_dir / "restore_log.jsonl", "a", encoding="utf-8") as f:
            for rec in log:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("summary: " + " ".join(f"{k}={v}" for k, v in counts.items())
          + f" mode={'apply' if apply else 'dry-run'}", file=out)
    return counts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("run_dir")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", metavar="GLOB")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args(argv)
    if not (Path(a.run_dir) / "manifest.jsonl").is_file():
        print(f"no manifest.jsonl in {a.run_dir}", file=sys.stderr)
        return 2
    c = restore(a.run_dir, a.apply, a.only, a.force)
    if not a.apply:
        return 0
    return 1 if (c["conflicts"] or c["errors"]) else 0


if __name__ == "__main__":
    sys.exit(main())
