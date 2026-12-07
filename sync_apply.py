"""Apply offset v2 to one song folder (SPEC-video-sync A + A9 + D1).

``apply(song_folder, dry_run, run_ctx)`` measures the offset (method A, with the
independent method-B cross-check), asks ``sync_policy.decide_write`` whether it
may be written, backs up and byte-patches only the ``video_start_time`` line of
song.ini, and merges the result into ``video_meta.json``.  Video files are never
modified, re-encoded, renamed or moved.
"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import backup_tools
import offset_envelope
import offset_v2
import run_cache
import sync_policy

META_NAME = "video_meta.json"
META_KEY = "offset_v2"
HAND_SET_HOLD_MS = 500.0     # larger changes to non-v1-signature existing values are held for review
AGREE_TOL_MS = 30.0          # A7: X = |offset - B| <= 30 ms
VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".flv", ".ogv")
_VST_VALUE_RE = re.compile(rb"(?im)^[ \t]*video_start_time[ \t]*=[ \t]*([^\r\n]*)")
_log = logging.getLogger("sync_apply")


@dataclass
class RunContext:
    """Per-run services.  ``backup`` is required for any non-dry-run write."""
    backup: backup_tools.BackupSession | None = None
    cache: run_cache.CacheDirs | None = None
    logger: logging.Logger | None = None
    fingerprint: bool = False        # also run the B3 tier-3 check (needs fpcalc)


_DEFAULT_CTX: RunContext | None = None


def default_run_ctx() -> RunContext:
    """Lazily-built process-wide context rooted at the repo (backups/, .cache/)."""
    global _DEFAULT_CTX
    if _DEFAULT_CTX is None:
        root = Path(os.environ.get("CH_SYNC_ROOT") or Path(__file__).resolve().parent)
        _DEFAULT_CTX = RunContext(backup=backup_tools.BackupSession(root / "backups"),
                                  cache=run_cache.CacheDirs(root / ".cache"))
    return _DEFAULT_CTX


def find_video(folder: Path):
    """Existing video file in the folder (``video.*`` preferred), else None."""
    vids = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
    for p in vids:
        if p.stem.lower() == "video":
            return p
    return vids[0] if vids else None


def _find_ini(folder: Path):
    for p in folder.iterdir():
        if p.is_file() and p.name.lower() == "song.ini":
            return p
    return None


def read_existing_offset(ini_path: Path):
    """Integer ``video_start_time`` in song.ini, or None when absent/unparseable."""
    m = _VST_VALUE_RE.search(Path(ini_path).read_bytes())
    if not m:
        return None
    try:
        return int(float(m.group(1).decode("ascii", "ignore").strip()))
    except ValueError:
        return None


def merge_meta(folder: Path, updates: dict, session: backup_tools.BackupSession | None) -> None:
    """Merge ``updates`` into video_meta.json (never clobbers other keys; atomic)."""
    path = folder / META_NAME
    data = run_cache.read_json(path, {}) if path.exists() else {}
    if not isinstance(data, dict):
        data = {}
    data.update(updates)
    if session is not None:
        with session.guard(path):
            run_cache.atomic_write_json(path, data)
    else:
        run_cache.atomic_write_json(path, data)


def _measure(audio, video, ctx: RunContext):
    """Method A + method B; cached by (song, video, algo) when a cache is available."""
    cpath = None
    if ctx.cache is not None:
        cpath = ctx.cache.win_path("sync-" + run_cache.pair_key(audio, video, offset_v2.ALGO_VERSION))
        hit = run_cache.read_json(cpath)
        if hit:
            return hit["a"], hit["b"]
    a = offset_v2.compute_offset_v2(audio, video)
    b = offset_envelope.compute_offset_envelope(audio, video) if a.get("status") not in (
        "error", "silent_video", "no_reference_audio") else {}
    a = {k: v for k, v in a.items() if k != "windows"}
    if cpath is not None and a.get("status") != "error":
        run_cache.atomic_write_json(cpath, {"a": a, "b": b})
    return a, b


def apply(song_folder, dry_run: bool = False, run_ctx: RunContext | None = None) -> dict:
    """Measure, decide and (unless ``dry_run``) write one folder.

    Returns a dict: ``status``, ``written`` (bool), ``decision`` (WriteDecision or
    None), ``offset_ms``, ``existing_ms``, ``confidence``, ``spread_ms``,
    ``agree``, ``flags``, ``dry_run``.
    """
    ctx = run_ctx or RunContext()
    log = ctx.logger or _log
    folder = Path(song_folder)
    res = dict(status="skipped", written=False, decision=None, offset_ms=None, existing_ms=None,
               confidence=0.0, spread_ms=None, agree=False, flags=[], dry_run=bool(dry_run))

    ini = _find_ini(folder)
    video = find_video(folder) if folder.is_dir() else None
    if ini is None or video is None:
        res["flags"] = ["no_song_ini" if ini is None else "no_video"]
        return res
    audio = offset_v2.find_song_audio(folder)
    existing = read_existing_offset(ini)
    res["existing_ms"] = existing
    meta = run_cache.read_json(folder / META_NAME, {}) if (folder / META_NAME).exists() else {}
    meta = meta if isinstance(meta, dict) else {}
    prev = meta.get(META_KEY) if isinstance(meta.get(META_KEY), dict) else {}

    if audio is None:   # no usable reference audio: report, never crash (3 dry-run errors were this)
        a, b = dict(status="no_reference_audio", flags=["no_reference_audio"]), {}
    else:
        a, b = _measure(audio, video, ctx)
    status = a.get("status", "error")
    flags = list(a.get("flags") or [])
    if meta.get("edition_flag"):
        flags.append("edition_flag")
    off = a.get("offset_ms")
    b_ms = b.get("offset_ms") if b.get("status") == "ok" else None
    agree = bool(off is not None and b_ms is not None and abs(off - b_ms) <= AGREE_TOL_MS)
    conf = float(a.get("confidence") or 0.0)
    spread = a.get("spread_ms")
    res.update(status=status, offset_ms=off, confidence=conf, spread_ms=spread, agree=agree, flags=flags)

    if status in ("error", "no_reference_audio") or off is None:
        # error: retried next run, nothing persisted.  silent/no audio/reject: persisted below.
        if status == "error":
            log.warning("offset v2 failed for %s: %s", folder.name, a.get("error"))
            return res
        decision = sync_policy.WriteDecision(False, None, status, f"status {status}")
    else:
        origin, old_conf = sync_policy.ORIGIN_UNRECORDED, None
        if existing is not None and prev.get("offset_ms") is not None \
                and prev.get("conf") is not None and int(round(prev["offset_ms"])) == existing:
            origin, old_conf = sync_policy.ORIGIN_V2, prev["conf"]
        fp = None
        if ctx.fingerprint:
            try:
                import video_screen
                fp = video_screen.compare_audio_fingerprint(audio, video, cache=ctx.cache).get("verdict")
            except Exception as exc:  # fingerprint is advisory
                log.info("fingerprint unavailable for %s: %s", folder.name, exc)
        decision = sync_policy.decide_write(
            existing_ms=existing, existing_origin=origin, existing_conf=old_conf, new_ms=off,
            conf=conf, spread_ms=spread or 0.0, agree=agree, flags=flags, status=status, fingerprint=fp)
    # Overnight 2026-12-05 rule: a LARGE change to an existing value that lacks the legacy-v1 signature
    # (v1 wrote multiples of 64 ms, never round hundreds) is probably deliberate/hand-set: hold it for review.
    if (decision.write and existing not in (None, 0) and abs(off - existing) > HAND_SET_HOLD_MS
            and not (existing % 64 == 0 and existing % 100 != 0)):
        decision = sync_policy.WriteDecision(False, None, "held_handset_large_delta",
                                             f"existing {existing} looks hand-set; change of {abs(off - existing):.0f} ms held for review")
    if decision.write and existing is not None and meta.get("manual_offset_ms") == existing:
        decision = sync_policy.WriteDecision(False, None, "held_manual",
                                             f"existing {existing} was set by hand in the review tool")
    res["decision"] = decision
    res["status"] = decision.status

    if dry_run:
        res["written"] = False
        return res

    if ctx.backup is None:
        raise RuntimeError("sync_apply.apply needs run_ctx.backup for non-dry-run writes")

    final = decision.status
    if decision.write:
        if backup_tools.write_video_start_time(ini, decision.value, ctx.backup) != "ok":
            final = "error"
            res["written"] = False
            log.error("song.ini write failed and was restored: %s", ini)
        else:
            res["written"] = True
    res["status"] = final

    record = dict(offset_ms=off, conf=conf, spread_ms=spread, n_windows=a.get("n_windows"),
                  n_cluster=a.get("n_cluster"), method_b_ms=b_ms, agree=agree, flags=flags,
                  existing_ms=existing, decision=final, origin="v2", algo_version=offset_v2.ALGO_VERSION,
                  updated_at=time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()))
    if res["written"]:
        record["offset_ms"] = decision.value
        record["written_ms"] = decision.value
        record["written_conf"] = conf
    else:  # keep the record of our own earlier write so its origin stays recognisable
        for k in ("written_ms", "written_conf"):
            if prev.get(k) is not None:
                record[k] = prev[k]
    merge_meta(folder, {META_KEY: record}, ctx.backup)
    return res
