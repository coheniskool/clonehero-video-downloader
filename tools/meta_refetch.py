"""Metadata-only yt-dlp refetch for every library folder with a stored URL (SPEC-video-sync B5 / T12).

No media is downloaded and the library is never written to. Input: .cache/library_scan.json (folders with `url`).
Output: .cache/meta_refetch.jsonl, one row per folder, appended as it goes (resumable: folders already
recorded with a definitive result are skipped; rows flagged transient are retried on the next run).
Uses COOKIES_FILE from local_config.py when it exists on disk; works without cookies.
Usage: python tools/meta_refetch.py [--limit N] [--delay 1.0] [--out PATH] [--scan PATH]
"""
import argparse, importlib.util, json, re, sys, time
from pathlib import Path

import yt_dlp

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCAN = ROOT / ".cache" / "library_scan.json"
DEFAULT_OUT = ROOT / ".cache" / "meta_refetch.jsonl"
TRANSIENT = re.compile(r"429|too many requests|timed out|timeout|temporar|5\d\d\b|connection|"
                       r"unable to download|confirm you.re not a bot|sign in to confirm|network|reset by peer", re.I)
PERMANENT = re.compile(r"private video|video unavailable|has been removed|no longer available|account.*terminated|"
                       r"copyright|not available in your country|blocked|members-only|age-restricted|"
                       r"this video is not available|does not exist|premiere", re.I)


def log(*a):
    print(*a, flush=True)


def cookies_file():
    """COOKIES_FILE from local_config.py (repo root), only if the file exists. Never raises."""
    p = ROOT / "local_config.py"
    if not p.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("_local_config_mr", p)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        cf = getattr(m, "COOKIES_FILE", None)
        return cf if cf and Path(cf).is_file() else None
    except Exception:
        return None


def ydl_opts(cookiefile=None):
    o = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
         "socket_timeout": 30, "retries": 1, "ignore_no_formats_error": True}
    if cookiefile:
        o["cookiefile"] = cookiefile
    return o


def row_from_info(folder, url, info):
    desc = (info.get("description") or "").strip()
    return {"folder": folder, "url": url, "id": info.get("id"), "title": info.get("title"),
            "channel": info.get("channel") or info.get("uploader"),
            "channel_is_verified": info.get("channel_is_verified"),
            "duration": info.get("duration"), "view_count": info.get("view_count"),
            "description": desc[:500], "availability": info.get("availability") or "public",
            "error": None, "transient": False}


def error_row(folder, url, msg, transient):
    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(msg)).strip()[:300]
    return {"folder": folder, "url": url, "id": None, "title": None, "channel": None,
            "channel_is_verified": None, "duration": None, "view_count": None, "description": "",
            "availability": "error" if transient else "unavailable", "error": msg, "transient": transient}


def fetch_one(url, opts, retries=3, backoff=5.0, sleep=time.sleep):
    """Return (info, None, False) or (None, message, transient). Backs off exponentially on transient errors."""
    msg = ""
    for attempt in range(retries + 1):
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
            if not info:
                return None, "no info returned", True
            return info, None, False
        except Exception as ex:  # yt_dlp.utils.DownloadError and friends
            msg = str(ex)
            if PERMANENT.search(msg) and not re.search(r"429|too many requests", msg, re.I):
                return None, msg, False
            if attempt < retries:
                sleep(min(backoff * (2 ** attempt), 120))
    return None, msg, True


def load_done(out):
    done = {}
    if Path(out).exists():
        for line in Path(out).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            done[r["folder"]] = r  # later lines win
    return done


def run(scan, out, limit=None, delay=1.0, sleep=time.sleep, cookiefile=None):
    entries = json.loads(Path(scan).read_text(encoding="utf-8"))
    todo_all = [(e["folder"], e["url"]) for e in entries if e.get("url")]
    log(f"folders with url: {len(todo_all)}")
    done = load_done(out)
    finished = {f for f, r in done.items() if not r.get("transient")}
    by_url = {r["url"]: r for r in done.values() if not r.get("transient")}
    todo = [(f, u) for f, u in todo_all if f not in finished]
    log(f"already done: {len(todo_all) - len(todo)}, remaining: {len(todo)}")
    if limit:
        todo = todo[:limit]
    opts = ydl_opts(cookiefile)
    n_ok = n_err = streak = 0
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, "a", encoding="utf-8") as fh:
        for i, (folder, url) in enumerate(todo, 1):
            if url in by_url:  # same URL already fetched for another folder: reuse, no request
                row = {**by_url[url], "folder": folder}
            else:
                info, err, transient = fetch_one(url, opts, sleep=sleep)
                row = row_from_info(folder, url, info) if info else error_row(folder, url, err, transient)
                if not row["transient"]:
                    by_url[url] = row
                streak = streak + 1 if row["transient"] else 0
                sleep(delay if streak < 3 else min(30 * streak, 300))
            fh.write(json.dumps(row, ensure_ascii=True) + "\n")
            fh.flush()
            if row["error"]:
                n_err += 1
            else:
                n_ok += 1
            if i % 25 == 0:
                log(f"{i}/{len(todo)} ok={n_ok} err={n_err}")
    log(f"fetched ok={n_ok} err={n_err} -> {out}")
    return n_ok, n_err


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scan", default=str(DEFAULT_SCAN))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between requests")
    a = ap.parse_args(argv)
    cf = cookies_file()
    log(f"cookies: {cf or 'none'}")
    run(a.scan, a.out, a.limit, a.delay, cookiefile=cf)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
