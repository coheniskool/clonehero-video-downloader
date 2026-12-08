"""Library orchestrator for the video-sync run (SPEC-video-sync B4, B5, D4, D6, D7; task T17).

DRY-RUN BY DEFAULT: nothing under a library root is written.  ``--apply`` enables writes, every one of
which goes through ``backup_tools`` (backup + fsynced manifest) so ``restore_backup.py`` can undo it.

Phases (``--phase``, default ``all``):
  resync    existing videos with audio -> offset v2 via sync_apply (policy + backup + manifest);
            silent videos are logged ``silent_video`` and left alone.
  screen    wrong-video screen of existing videos (report only): runs/<id>/screen_report.csv.
            Nothing is ever moved, deleted or rewritten because of it.
  download  folders without a video: search, screen, (apply only) staged download + fingerprint +
            offset check, capped by the persisted DownloadBudget (50 total).  Dry-run only lists the
            chosen candidates: searching is free, downloading is not.

Outputs in runs/<run_id>/: plan.jsonl (every planned/applied change), events.jsonl, run.log,
screen_report.csv, summary.md.  Measurements are cached through run_cache, so re-runs re-score cheaply.

Usage:
  python tools/run_library.py                       # dry run on the default roots
  python tools/run_library.py --apply               # backups go to M:\\_ch_sync_backups\\<run_id>
"""
from __future__ import annotations

import argparse
import csv
import fnmatch
import json
import logging
import ntpath
import os
import random
import re
import shutil
import sys
import time
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backup_tools  # noqa: E402
import offset_v2  # noqa: E402
import run_cache  # noqa: E402
import sync_apply  # noqa: E402
import sync_policy  # noqa: E402
import video_screen  # noqa: E402

DEFAULT_ROOTS = [r"M:\_Organized\Test", r"F:\Clone Hero\Library\Songs", r"M:\_Organized\Songs"]
DEFAULT_BACKUP_ROOT = r"M:\_ch_sync_backups"
SHUFFLE_SEED = 20261205
DUP_RE = re.compile(r"\[dup\d*\]", re.I)
REVIEW_DIRS = {"_needs_review", "_duplicates_review"}
# Same set as CH-VideoScript.VIDEO_FILE_EXTENSIONS (D1: "no video file of any extension").
VIDEO_FILE_EXTENSIONS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".flv", ".mp3", ".m4a"}
PHASES = ("resync", "screen", "download")
SCREEN_COLUMNS = ["folder", "verdict", "reasons", "title", "channel", "url", "video_dur", "song_dur",
                  "delta_s", "fp_sim", "fp_shift_s", "has_audio"]


# ------------------------------------------------------------------ hooks (monkeypatchable)
def _has_audio(video) -> bool:
    return offset_v2.has_audio_stream(video)


def _probe_duration(path):
    return offset_v2.probe_duration(path)


def _fingerprint(audio, video, cache, song_dur=None, video_dur=None):
    return video_screen.compare_audio_fingerprint(audio, video, cache=cache, song_dur=song_dur,
                                                  video_dur=video_dur)


_CH = None


def _ch():
    """Lazy import of CH-VideoScript.py (heavy; only the download phase needs it)."""
    global _CH
    if _CH is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("ch_video_script_runlib", ROOT / "CH-VideoScript.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _CH = mod
    return _CH


def default_search(query, artist, title, folder):
    return _ch().search_youtube_candidates(query, artist, title, 8, song_folder=str(folder))


def default_download(url, dest_dir):
    """Download the merged video into ``dest_dir`` (staging); return the file path or None."""
    ch = _ch()
    import yt_dlp
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    opts = {"outtmpl": str(dest_dir / "video.%(ext)s"), "overwrites": True, "noplaylist": 1,
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo[ext=webm][vcodec=vp8]+bestaudio[ext=webm]"
                      "/best[ext=mp4]/best[ext=webm][vcodec=vp8]/best"}
    if getattr(ch, "COOKIES_FILE", None):
        opts["cookiefile"] = ch.COOKIES_FILE
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    vids = sorted(p for p in dest_dir.iterdir() if p.suffix.lower() in sync_apply.VIDEO_EXTS)
    return vids[0] if vids else None


# ------------------------------------------------------------------ helpers
def is_skipped(path) -> bool:
    return any(DUP_RE.search(p) or p.lower() in REVIEW_DIRS for p in Path(path).parts)


def _ini_value(ini: Path, key: str):
    m = re.search(rb"(?im)^[ \t]*" + key.encode() + rb"[ \t]*=[ \t]*([^\r\n]*)", ini.read_bytes())
    return m.group(1).decode("utf-8", "ignore").strip() if m else None


def song_info(folder: Path, ini: Path) -> dict:
    info = {"folder": folder.name}
    for k in ("name", "artist", "album", "song_length"):
        info[k] = _ini_value(ini, k) or ""
    return info


def _song_dur_s(info):
    try:
        return float(info.get("song_length")) / 1000.0
    except (TypeError, ValueError):
        return None


def enumerate_folders(roots, only=None, limit=None):
    """Song folders (contain song.ini), skipping [dupN] / review dirs.  Does not descend into songs."""
    out = []
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not (DUP_RE.search(d) or d.lower() in REVIEW_DIRS))
            if any(f.lower() == "song.ini" for f in filenames):
                dirnames[:] = []
                p = Path(dirpath)
                if only and not (fnmatch.fnmatch(p.name, only) or fnmatch.fnmatch(str(p), only)):
                    continue
                out.append(p)
    return out[:limit] if limit else out


def find_ini(folder: Path):
    return next((p for p in folder.iterdir() if p.is_file() and p.name.lower() == "song.ini"), None)


def has_any_video(folder: Path) -> bool:
    return any(p.is_file() and p.suffix.lower() in VIDEO_FILE_EXTENSIONS for p in folder.iterdir())


_DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")


def _inside(child, parent) -> bool:
    """True if child is parent or somewhere below it.

    Windows drive paths (``M:\\...``) are compared with Windows rules on every OS: elsewhere
    ``os.path.realpath`` would treat ``M:\\x`` as a relative name and resolve it into the current
    directory, making the safety check refuse a valid backup root.
    """
    if os.name != "nt" and (_DRIVE_PATH_RE.match(str(child)) or _DRIVE_PATH_RE.match(str(parent))):
        try:
            PureWindowsPath(ntpath.normpath(str(child))).relative_to(PureWindowsPath(ntpath.normpath(str(parent))))
            return True
        except ValueError:
            return False
    try:
        Path(os.path.realpath(child)).relative_to(Path(os.path.realpath(parent)))
        return True
    except ValueError:
        return False


def check_backup_root(backup_root, roots, cache_root, repo=ROOT):
    """Return an error string if the backup root is somewhere it must not be, else None."""
    for label, bad in [("the repository directory", repo), ("the cache directory", cache_root),
                       *[("library root " + str(r), r) for r in roots]]:
        if _inside(backup_root, bad):
            return f"backup root {backup_root} is inside {label} ({bad}); refusing to start"
    return None


def load_refetch(path):
    rows = {}
    if Path(path).is_file():
        for line in open(path, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("folder") and not r.get("error"):
                rows[os.path.normcase(os.path.abspath(r["folder"]))] = r
    return rows


class Recorder:
    def __init__(self, run_dir: Path):
        self.run_dir = run_dir
        run_dir.mkdir(parents=True, exist_ok=True)
        self.events = open(run_dir / "events.jsonl", "a", encoding="utf-8")
        self.plan = open(run_dir / "plan.jsonl", "a", encoding="utf-8")
        self.counts: dict = {}
        self.log = logging.getLogger("run_library." + run_dir.name)
        self.log.setLevel(logging.INFO)
        self.log.handlers[:] = [logging.FileHandler(run_dir / "run.log", encoding="utf-8")]

    def emit(self, phase, folder, status, before=None, after=None, confidence=None, reason="", plan=True, **extra):
        rec = {"ts": time.time(), "phase": phase, "folder": str(folder), "before": before, "after": after,
               "confidence": confidence, "status": status, "reason": reason, **extra}
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        self.events.write(line)
        self.events.flush()
        if plan:
            self.plan.write(line)
            self.plan.flush()
        self.counts[(phase, status)] = self.counts.get((phase, status), 0) + 1
        self.log.info("%s %s %s %s", phase, status, folder, reason)

    def close(self):
        self.events.close()
        self.plan.close()
        for h in self.log.handlers:
            h.close()


# ------------------------------------------------------------------ phases
def phase_resync(folders, ctx, apply, rec):
    for folder in folders:
        video = sync_apply.find_video(folder)
        if video is None:
            continue
        if not _has_audio(video):
            rec.emit("resync", folder, "silent_video", reason="video has no audio stream; no change")
            continue
        try:
            res = sync_apply.apply(folder, dry_run=not apply, run_ctx=ctx)
        except Exception as exc:  # one bad folder must not end the run
            rec.emit("resync", folder, "error", reason=str(exc))
            continue
        d = res.get("decision")
        will_write = bool(d and d.write)
        status = res["status"]
        if not apply and will_write:
            status = "would_write"
        rec.emit("resync", folder, status, before=res.get("existing_ms"),
                 after=d.value if will_write else None, confidence=res.get("confidence"),
                 reason=d.reason if d else ",".join(res.get("flags") or []),
                 applied=bool(res.get("written")), agree=res.get("agree"), spread_ms=res.get("spread_ms"))


def _soft_sum(reasons):
    return sum(int(m) for r in reasons if "duration" not in r for m in re.findall(r"\((-\d+)\)", r))


def _screen_reasons(row, info, song_dur, video_dur):
    """Tier 1-2 screen: the full metadata screen when metadata was refetched, else duration only.

    Returns (reasons, hard, soft, duration_check, delta_s)."""
    if not row:
        check, delta = video_screen.screen_duration(video_dur, song_dur)
        if check == "hard":
            return [f"duration delta {delta:+.0f}s out of range"], True, False, check, delta
        if check == "soft":
            return [f"duration delta {delta:+.0f}s suspect"], False, True, check, delta
        return [], False, False, check, delta
    cand = {**row, "duration": video_dur or row.get("duration")}
    res = video_screen.screen_metadata(cand, {**info, "song_dur_s": song_dur})
    reasons = list(res.reasons)
    soft = res.duration_check == "soft" or _soft_sum(reasons) <= -25
    delta = (video_dur - song_dur) if video_dur and song_dur else None
    return reasons, res.hard_reject, soft, res.duration_check, delta


def _fingerprint_check(audio, video, ctx, song_dur, video_dur, has_audio):
    """Tier 3. Returns (fingerprint result dict, reasons, hard, soft); advisory when fpcalc is missing."""
    if not has_audio or audio is None:
        return {}, [], False, False
    try:
        fp = _fingerprint(audio, video, ctx.cache, song_dur, video_dur) or {}
    except Exception as exc:  # fpcalc missing etc.: advisory
        return {}, [f"fingerprint unavailable: {exc}"], False, False
    if fp.get("verdict") == "different":
        return fp, ["fingerprint different"], True, False
    if fp.get("verdict") == "uncertain":
        return fp, ["fingerprint uncertain"], False, True
    return fp, [], False, False


def _read_meta_dict(folder):
    meta = run_cache.read_json(folder / sync_apply.META_NAME, {})
    return meta if isinstance(meta, dict) else {}


def screen_one(folder, refetch, ctx):
    ini = find_ini(folder)
    video = sync_apply.find_video(folder)
    info = song_info(folder, ini)
    song_dur = _song_dur_s(info)
    video_dur = _probe_duration(video)
    audio = offset_v2.find_song_audio(folder)
    has_audio = bool(_has_audio(video))
    meta = _read_meta_dict(folder)
    row = refetch.get(os.path.normcase(os.path.abspath(folder))) or {}
    url = row.get("url") or meta.get("url") or ""
    reasons, hard, soft, check, delta = _screen_reasons(row, info, song_dur, video_dur)
    fp, fp_reasons, fp_hard, fp_soft = _fingerprint_check(audio, video, ctx, song_dur, video_dur, has_audio)
    reasons += fp_reasons
    hard, soft = hard or fp_hard, soft or fp_soft
    verdict = "likely_wrong" if hard else "suspect" if soft else "ok"
    if verdict == "ok" and not has_audio and not url:
        verdict = "duration_only"
    return {"folder": str(folder), "verdict": verdict, "reasons": "; ".join(reasons),
            "title": row.get("title") or meta.get("title") or "", "channel": row.get("channel") or "",
            "url": url, "video_dur": video_dur, "song_dur": song_dur, "delta_s": delta,
            "fp_sim": fp.get("sim"), "fp_shift_s": fp.get("lag_s"), "has_audio": has_audio}


def phase_screen(folders, ctx, refetch, rec):
    with open(rec.run_dir / "screen_report.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, SCREEN_COLUMNS)
        w.writeheader()
        for folder in folders:
            if sync_apply.find_video(folder) is None:
                continue
            try:
                row = screen_one(folder, refetch, ctx)
            except Exception as exc:
                rec.emit("screen", folder, "error", reason=str(exc), plan=False)
                continue
            w.writerow(row)
            rec.emit("screen", folder, row["verdict"], reason=row["reasons"], plan=False)


def eligible_for_download(folder, attempted):
    ini = find_ini(folder)
    if ini is None or has_any_video(folder) or str(folder) in attempted:
        return False
    return offset_v2.find_song_audio(folder) is not None and bool(_ini_value(ini, "song_length"))


def order_for_download(folders):
    """F: library first (enumeration order), everything else shuffled with a fixed seed."""
    first = [f for f in folders if str(f).upper().startswith("F:")]
    rest = [f for f in folders if f not in first]
    random.Random(SHUFFLE_SEED).shuffle(rest)
    return first + rest


def _copy_verified(src: Path, dest: Path, session):
    """Copy ``src`` to ``dest`` via temp name + os.replace, hash-verified, manifest ``create``."""
    tmp = dest.with_name(dest.name + f".tmp{os.getpid()}")
    with session.guard(dest):
        try:
            shutil.copyfile(src, tmp)
            if backup_tools.sha256_file(tmp) != backup_tools.sha256_file(src):
                raise backup_tools.BackupError("copy hash mismatch")
            os.replace(tmp, dest)
        finally:
            if tmp.exists():
                tmp.unlink()


def phase_download(folders, ctx, apply, rec, cache_root, cap, search_fn, download_fn, delay, max_downloads=None):
    budget_path = Path(os.environ.get("CH_DOWNLOAD_BUDGET_PATH") or cache_root / "download_budget.json")
    if apply:
        try:
            budget = run_cache.DownloadBudget(budget_path, min(cap, run_cache.HARD_CAP))
        except run_cache.BudgetCorrupt as exc:
            rec.emit("download", "-", "budget_corrupt", reason=str(exc))
            return
        attempted = {f.get("folder") for f in budget.fetches}
    else:  # dry-run: read the budget file without creating or touching it
        data = run_cache.read_json(budget_path, {}) or {}
        budget = None
        attempted = {f.get("folder") for f in data.get("fetches", [])}
    errors, last_search = 0, 0.0
    for folder in order_for_download(folders):
        if not eligible_for_download(folder, attempted):
            continue
        if apply and budget.remaining <= 0:
            rec.emit("download", folder, "budget_exhausted", reason=f"{budget.used}/{budget.cap} used")
            break
        if errors >= 3:
            rec.emit("download", folder, "search_aborted", reason="3 consecutive search errors")
            break
        ini = find_ini(folder)
        info = song_info(folder, ini)
        wait = delay - (time.time() - last_search)
        if wait > 0:
            time.sleep(wait)
        last_search = time.time()
        try:
            cands = search_fn(f"{info['artist']} {info['name']}".strip(), info["artist"], info["name"], folder)
            errors = 0
        except Exception as exc:
            errors += 1
            rec.emit("download", folder, "search_error", reason=str(exc))
            continue
        ranked = [(c, r) for c, r in video_screen.rank_candidates(
            list(cands or []), {**info, "song_dur_s": _song_dur_s(info)}) if r.verdict == "pass"][:2]
        if not ranked:
            rec.emit("download", folder, "no_candidate", reason="no passing candidate; 0 fetches")
            continue
        if not apply:
            rec.emit("download", folder, "would_download", after=ranked[0][0].get("url"),
                     confidence=ranked[0][1].score, reason="; ".join(ranked[0][1].reasons),
                     candidates=[c.get("url") for c, _ in ranked])
            continue
        _download_folder(folder, info, ranked, ctx, budget, rec, cache_root, download_fn, max_downloads)


def _download_folder(folder, info, ranked, ctx, budget, rec, cache_root, download_fn, max_downloads):
    audio = offset_v2.find_song_audio(folder)
    stage = cache_root / "staging" / run_cache.hashlib.sha1(str(folder).encode()).hexdigest()[:16]
    for cand, res in ranked:
        url = cand.get("url")
        try:
            token = budget.reserve(str(folder), url)
        except run_cache.BudgetExhausted as exc:
            rec.emit("download", folder, "budget_exhausted", reason=str(exc))
            return
        try:
            staged = download_fn(url, stage / f"c{token}")
        except Exception as exc:
            staged, err = None, str(exc)
        else:
            err = "no file produced"
        if not staged:
            budget.commit(token, "failed")
            rec.emit("download", folder, "download_failed", after=url, reason=err)
            continue
        budget.commit(token, "ok")
        staged = Path(staged)
        fp = None
        try:
            fp = (_fingerprint(audio, staged, ctx.cache, _song_dur_s(info), _probe_duration(staged)) or {}).get("verdict")
        except Exception:
            pass
        a, b = sync_apply._measure(audio, staged, ctx)
        b_ms = b.get("offset_ms") if b.get("status") == "ok" else None
        agree = bool(a.get("offset_ms") is not None and b_ms is not None
                     and abs(a["offset_ms"] - b_ms) <= sync_apply.AGREE_TOL_MS)
        conf = float(a.get("confidence") or 0.0)
        accepted = fp == "match" or (fp in (None, "uncertain") and a.get("status") == "ok"
                                     and conf >= sync_policy.ACCEPT_CONF and agree)
        if not accepted:
            rec.emit("download", folder, "rejected_staged", after=url, confidence=conf,
                     reason=f"fingerprint={fp} offset_status={a.get('status')} conf={conf:.2f} agree={agree}; kept in {staged}")
            continue
        dest = folder / f"video{staged.suffix.lower()}"
        _copy_verified(staged, dest, ctx.backup)
        sync_apply.merge_meta(folder, {"url": url, "title": cand.get("title"), "confidence": res.score}, ctx.backup)
        out = sync_apply.apply(folder, dry_run=False, run_ctx=ctx)
        d = out.get("decision")
        rec.emit("download", folder, "downloaded", before=out.get("existing_ms"),
                 after=d.value if d and d.write else None, confidence=conf, reason=f"{url}; fp={fp}; {d.reason if d else ''}",
                 applied=bool(out.get("written")))
        return
    rec.emit("download", folder, "no_accepted_candidate", reason="max 2 candidates tried")


# ------------------------------------------------------------------ main
def write_summary(rec, args, run_id, mode):
    lines = [f"# Run {run_id} ({mode})", "", f"roots: {', '.join(map(str, args.roots))}", ""]
    for (phase, status), n in sorted(rec.counts.items()):
        lines.append(f"- {phase} / {status}: {n}")
    (rec.run_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="default: plan only, zero library writes")
    g.add_argument("--apply", action="store_true", help="perform writes (backed up, manifest-logged)")
    ap.add_argument("--roots", nargs="+", default=DEFAULT_ROOTS)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--only", metavar="GLOB", help="match folder name or full path")
    ap.add_argument("--run-id")
    ap.add_argument("--phase", choices=("all",) + PHASES, default="all")
    ap.add_argument("--backup-root", default=DEFAULT_BACKUP_ROOT)
    ap.add_argument("--runs-root", default=str(ROOT / "runs"))
    ap.add_argument("--cache-root", default=str(ROOT / ".cache"))
    ap.add_argument("--cap", type=int, default=run_cache.HARD_CAP)
    ap.add_argument("--search-delay", type=float, default=1.5)
    ap.add_argument("--fingerprint", action="store_true", help="also fingerprint-check resync decisions")
    return ap


def main(argv=None, search_fn=None, download_fn=None) -> int:
    args = build_parser().parse_args(argv)
    apply = bool(args.apply)
    if not 0 <= args.cap <= run_cache.HARD_CAP:
        print(f"ERROR: --cap must be 0..{run_cache.HARD_CAP}", file=sys.stderr)
        return 2
    cache_root = Path(args.cache_root)
    err = check_backup_root(args.backup_root, args.roots, cache_root)
    if err:
        print("ERROR: " + err, file=sys.stderr)
        return 2
    run_id = args.run_id or backup_tools.new_run_id()
    rec = Recorder(Path(args.runs_root) / run_id)
    session = backup_tools.BackupSession(args.backup_root, run_id) if apply else None
    ctx = sync_apply.RunContext(backup=session, cache=run_cache.CacheDirs(cache_root), logger=rec.log,
                                fingerprint=args.fingerprint)
    phases = PHASES if args.phase == "all" else (args.phase,)
    folders = enumerate_folders(args.roots, args.only, args.limit)
    rec.log.info("run %s apply=%s folders=%d phases=%s", run_id, apply, len(folders), phases)
    try:
        if "resync" in phases:
            phase_resync(folders, ctx, apply, rec)
        if "screen" in phases:
            phase_screen(folders, ctx, load_refetch(cache_root / "meta_refetch.jsonl"), rec)
        if "download" in phases:
            phase_download(folders, ctx, apply, rec, cache_root, args.cap, search_fn or default_search,
                           download_fn or default_download, args.search_delay)
    finally:
        mode = "apply" if apply else "dry-run"
        write_summary(rec, args, run_id, mode)
        rec.close()
    print(f"run {run_id} ({'apply' if apply else 'dry-run'}): {Path(args.runs_root) / run_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
