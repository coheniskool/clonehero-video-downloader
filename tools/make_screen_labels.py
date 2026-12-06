"""Build the blind-labelling CSV for the wrong-video screen evaluation (SPEC-video-sync C3 / T13 prep).

Output research/eval/screen_candidates.csv: ~150 rows = stored library videos (sampled, seeded, from
.cache/meta_refetch.jsonl joined with .cache/library_scan.json) PLUS realistic wrong-video candidates
harvested with free yt-dlp metadata searches (`ytsearch8:`, extract_flat, NO media download, throttled,
resumable via .cache/screen_search.jsonl). The `label` column is left EMPTY for a separate labelling agent
(right|wrong_lyric|wrong_gameplay|wrong_cover_live|wrong_other). video_screen is NOT applied here, and the
row origin is kept out of the CSV (written to screen_candidates_source.json) so labelling stays blind.
The library is read-only. Usage:
  python tools/make_screen_labels.py [--n-total 150] [--n-songs 25] [--seed 7] [--delay 1.0] [--no-search]
"""
import argparse, csv, json, random, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SUFFIXES = ["lyrics", "karaoke", "gameplay clone hero", "cover", "live", "reaction"]
FIELDS = ["row_id", "folder", "name", "artist", "song_length", "title", "channel", "duration", "url",
          "description", "label"]


def log(*a):
    print(*a, flush=True)


def load_jsonl(path):
    rows = []
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def load_songs(scan):
    """folder -> {name, artist, song_length}; only entries with name and artist."""
    out = {}
    for e in json.loads(Path(scan).read_text(encoding="utf-8")):
        ini = e.get("ini") or {}
        if ini.get("name") and ini.get("artist"):
            out[e["folder"]] = {"name": ini["name"], "artist": ini["artist"],
                                "song_length": ini.get("song_length") or ""}
    return out


def positive_pool(refetch_path, songs):
    pool = []
    for r in load_jsonl(refetch_path):
        if r.get("error") or not r.get("title") or r.get("folder") not in songs:
            continue
        pool.append((r["folder"], r))
    return pool


def search_cache_key(folder, query):
    return f"{folder}||{query}"


def default_search(query, cookiefile=None):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "extract_flat": True,
            "socket_timeout": 30, "retries": 1}
    if cookiefile:
        opts["cookiefile"] = cookiefile
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch8:{query}", download=False)
    return [{"title": e.get("title"), "channel": e.get("channel") or e.get("uploader"),
             "duration": e.get("duration"), "url": e.get("url") or e.get("webpage_url"),
             "description": (e.get("description") or "")[:500]} for e in (info or {}).get("entries") or []]


def harvest(songs, cache_path, n_songs, per_song, seed, delay, search=default_search, sleep=time.sleep):
    """Run searches for n_songs seeded songs; resumable (queries already in cache_path are skipped)."""
    rng = random.Random(seed)
    folders = sorted(songs)
    rng.shuffle(folders)
    chosen = folders[:n_songs]
    done = {r["key"] for r in load_jsonl(cache_path) if not r.get("error")}
    Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
    streak = 0
    with open(cache_path, "a", encoding="utf-8") as fh:
        for i, folder in enumerate(chosen):
            s = songs[folder]
            for suf in [SUFFIXES[(i + j) % len(SUFFIXES)] for j in range(per_song)]:
                query = f"{s['artist']} {s['name']} {suf}"
                key = search_cache_key(folder, query)
                if key in done:
                    continue
                try:
                    results, err = search(query), None
                except Exception as ex:
                    results, err = [], str(ex)[:200]
                fh.write(json.dumps({"key": key, "folder": folder, "query": query, "results": results,
                                     "error": err}, ensure_ascii=True) + "\n")
                fh.flush()
                streak = streak + 1 if err else 0
                if streak >= 3:
                    log("3 consecutive search errors; stopping harvest (rerun to resume)")
                    return chosen
                sleep(delay)
    return chosen


def build_rows(songs, refetch_path, cache_path, n_total, seed):
    rng = random.Random(seed)
    stored_urls = {r.get("url") for r in load_jsonl(refetch_path)}
    negs = []
    for r in load_jsonl(cache_path):
        if r.get("error") or r["folder"] not in songs:
            continue
        for c in r["results"][:3]:  # top results per query keep it realistic
            if c.get("title") and c.get("url") and c["url"] not in stored_urls:
                negs.append((r["folder"], c, r["query"]))
    seen, uniq = set(), []
    for t in negs:
        if (t[0], t[1]["url"]) not in seen:
            seen.add((t[0], t[1]["url"]))
            uniq.append(t)
    rng.shuffle(uniq)
    n_neg = min(len(uniq), n_total // 2)
    negs = uniq[:n_neg]
    pool = positive_pool(refetch_path, songs)
    rng.shuffle(pool)
    pos = pool[:n_total - n_neg]
    rows, source = [], {}
    for folder, r in pos:
        rows.append((folder, {"title": r["title"], "channel": r.get("channel"), "duration": r.get("duration"),
                              "url": r["url"], "description": r.get("description") or ""}))
        source[len(rows)] = "stored"
    for folder, c, q in negs:
        rows.append((folder, c))
        source[len(rows)] = f"search: {q}"
    order = list(range(len(rows)))
    rng.shuffle(order)
    out, src_out = [], {}
    for new_id, old in enumerate(order, 1):
        folder, c = rows[old]
        s = songs[folder]
        rid = f"r{new_id:04d}"
        out.append({"row_id": rid, "folder": folder, "name": s["name"], "artist": s["artist"],
                    "song_length": s["song_length"], "title": c.get("title"), "channel": c.get("channel"),
                    "duration": c.get("duration"), "url": c.get("url"),
                    "description": (c.get("description") or "").replace("\r", " ").replace("\n", " "),
                    "label": ""})
        src_out[rid] = source[old + 1]
    return out, src_out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scan", default=str(ROOT / ".cache" / "library_scan.json"))
    ap.add_argument("--refetch", default=str(ROOT / ".cache" / "meta_refetch.jsonl"))
    ap.add_argument("--search-cache", default=str(ROOT / ".cache" / "screen_search.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "research" / "eval" / "screen_candidates.csv"))
    ap.add_argument("--n-total", type=int, default=150)
    ap.add_argument("--n-songs", type=int, default=25)
    ap.add_argument("--per-song", type=int, default=3, help="queries per song")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--no-search", action="store_true", help="skip harvesting; use whatever is cached")
    a = ap.parse_args(argv)
    songs = load_songs(a.scan)
    if not a.no_search:
        # candidates for negative queries: songs with a stored, fetched video (so the song is real)
        have = {f for f, _ in positive_pool(a.refetch, songs)}
        harvest({f: s for f, s in songs.items() if f in have} or songs, a.search_cache,
                a.n_songs, a.per_song, a.seed, a.delay)
    rows, source = build_rows(songs, a.refetch, a.search_cache, a.n_total, a.seed)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    out.with_name("screen_candidates_source.json").write_text(json.dumps(source, indent=1), encoding="utf-8")
    log(f"wrote {len(rows)} rows -> {out}")
    return rows


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
