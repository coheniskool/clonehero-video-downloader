"""Backup-before-write helpers for the video-sync run (SPEC-video-sync D1-D2).

Every library write must go through ``BackupSession.guard(path)`` (or the
helpers built on it).  The original is copied into ``backups/<run_id>/files``
and its hash verified *before* the original is touched; each operation is
recorded in an append-only, fsynced ``manifest.jsonl`` as a ``pre`` record
followed by a ``post`` record.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

MANIFEST_NAME = "manifest.jsonl"
_CHUNK = 1 << 20

_VST_RE = re.compile(rb"(?im)^([ \t]*)video_start_time([ \t]*=[ \t]*)[^\r\n]*")
_SONG_HDR_RE = re.compile(rb"(?im)^[ \t]*\[song\][ \t]*(\r\n|\n|\r|$)")


class BackupError(RuntimeError):
    pass


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def new_run_id(now: float | None = None) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now))


def rel_backup_path(path) -> Path:
    """Map an absolute path to ``<drive letter>/<path below drive>``."""
    p = Path(os.path.abspath(path))
    drive = p.drive
    if len(drive) == 2 and drive[1] == ":":
        letter = drive[0].upper()
    elif drive:  # UNC share
        letter = "UNC_" + re.sub(r"[^A-Za-z0-9_.-]+", "_", drive.strip("\\/"))
    else:
        letter = "_root"
    below = p.parts[1:] if p.anchor else p.parts
    return Path(letter, *below)


def atomic_write_bytes(path, data: bytes) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


class BackupSession:
    def __init__(self, backup_root, run_id: str | None = None):
        self.run_id = run_id or new_run_id()
        self.run_dir = Path(backup_root) / self.run_id
        self.files_dir = self.run_dir / "files"
        self.manifest_path = self.run_dir / MANIFEST_NAME
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._next_op = self._last_op_id() + 1

    def _last_op_id(self) -> int:
        last = 0
        if self.manifest_path.exists():
            for rec in read_manifest(self.run_dir):
                last = max(last, int(rec["op_id"]))
        return last

    def _append(self, rec: dict) -> None:
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with open(self.manifest_path, "ab") as f:
            f.write(line.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())

    def begin(self, path) -> int:
        """Back up ``path`` (if it exists) and log the pre record; return op_id.

        The backup copy is written and hash-verified before returning, so the
        caller may then safely modify the original.
        """
        path = os.path.abspath(path)
        op_id = self._next_op
        self._next_op += 1
        rec = {
            "ts": time.time(), "run_id": self.run_id, "op_id": op_id,
            "phase": "pre", "path": path,
        }
        if os.path.isfile(path):
            before = sha256_file(path)
            dest = self.files_dir / rel_backup_path(path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():  # same file modified twice in one run
                dest = dest.with_name(f"{dest.name}.op{op_id}")
            shutil.copy2(path, dest)
            if sha256_file(dest) != before:
                dest.unlink()
                raise BackupError(f"backup hash mismatch for {path}")
            rec.update(action="modify", backup_path=str(dest),
                       sha256_before=before, size_before=os.path.getsize(path))
        else:
            rec.update(action="create", backup_path=None,
                       sha256_before=None, size_before=None)
        self._append(rec)
        return op_id

    def end(self, op_id: int, path, status: str = "ok") -> None:
        path = os.path.abspath(path)
        if os.path.isfile(path):
            after, size = sha256_file(path), os.path.getsize(path)
        else:
            after, size = None, None
        self._append({"ts": time.time(), "op_id": op_id, "phase": "post",
                      "sha256_after": after, "size_after": size,
                      "status": status})

    @contextlib.contextmanager
    def guard(self, path):
        """``with session.guard(p): <write p>`` -- backup, run, record post."""
        op_id = self.begin(path)
        try:
            yield op_id
        except BaseException:
            self.end(op_id, path, "failed")
            raise
        self.end(op_id, path, "ok")

    def write_bytes(self, path, data: bytes) -> None:
        with self.guard(path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            atomic_write_bytes(path, data)


def read_manifest(run_dir) -> list[dict]:
    p = Path(run_dir) / MANIFEST_NAME
    recs = []
    if not p.exists():
        return recs
    with open(p, "rb") as f:
        for raw in f:
            raw = raw.strip()
            if not raw:
                continue
            try:
                recs.append(json.loads(raw.decode("utf-8")))
            except ValueError:
                continue  # torn final line from a crash
    return recs


# ---------------------------------------------------------------- song.ini

def _patch_ini_bytes(data: bytes, value: int) -> bytes:
    new_val = str(int(value)).encode("ascii")
    if _VST_RE.search(data):
        return _VST_RE.sub(lambda m: m.group(1) + b"video_start_time"
                           + m.group(2) + new_val, data, count=1)
    m = _SONG_HDR_RE.search(data)
    if not m:
        raise BackupError("song.ini has no [song] header")
    eol = b"\r\n" if b"\r\n" in data else (b"\r" if b"\r" in data and b"\n" not in data else b"\n")
    line = b"video_start_time = " + new_val + eol
    if m.group(1) == b"":  # header is last line without terminator
        return data + eol + line
    return data[:m.end()] + line + data[m.end():]


def _other_lines(data: bytes) -> list[bytes]:
    return [ln for ln in data.splitlines(keepends=True)
            if not re.match(rb"(?i)[ \t]*video_start_time[ \t]*=", ln)]


def write_video_start_time(ini_path, value_ms: int, session: BackupSession) -> str:
    """Byte-level patch of only the ``video_start_time`` line (D1).

    Returns ``"ok"`` or ``"error"``.  On error the original bytes are restored
    immediately and the manifest post record says ``failed``.
    """
    ini_path = Path(ini_path)
    original = ini_path.read_bytes()
    patched = _patch_ini_bytes(original, value_ms)
    op_id = session.begin(ini_path)
    status = "ok"
    try:
        atomic_write_bytes(ini_path, patched)
        written = ini_path.read_bytes()
        # other lines must be byte-identical (insertion keeps all of them)
        if (written != patched
                or _other_lines(written) != _other_lines(original)
                or not _VST_RE.search(written)):
            raise BackupError("post-write verification failed")
    except Exception:
        atomic_write_bytes(ini_path, original)
        status = "error"
    session.end(op_id, ini_path, "ok" if status == "ok" else "failed")
    return status
