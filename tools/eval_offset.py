"""Offset accuracy evaluation (SPEC-video-sync C1/C2, task T7).

Runs method A (offset_v2), method B (offset_envelope) and legacy v1 on
(a) every row of .cache/synth/truth.csv and (b) real library videos from .cache/library_scan.json
(read-only; v1 audio is extracted into .cache/offset_results/tmp, never into the library).
Per (song, video, method, version) results are cached in .cache/offset_results/ via run_cache keys.

Usage: python tools/eval_offset.py [--only synth|real] [--limit N] [--rescore] [--workers 4]
Outputs: research/eval/offset_synth.csv, offset_real.csv, offset_summary.md
"""
import argparse, csv, json, os, re, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import run_cache  # noqa: E402

CACHE = ROOT / ".cache" / "offset_results"
OUT = ROOT / "research" / "eval"
SKIP = re.compile(r"\[dup\d*\]|_needs_review|_duplicates_review", re.I)
AGREE_MS = 30.0
V1_VERSION = "v1"
import offset_envelope as _oe  # noqa: E402
B_VERSION = _oe.ALGO_VERSION


def versions():
    import offset_v2
    return {"A": offset_v2.ALGO_VERSION, "B": B_VERSION, "v1": V1_VERSION}


def _cache_path(method, song, video, version):
    return CACHE / f"{method}_{run_cache.pair_key(song, video, f'{method}:{version}')}.json"


def _run_method(method, song, video):
    """Compute one method; returns a plain-JSON dict."""
    if method == "A":
        import offset_v2
        r = offset_v2.compute_offset_v2(song, video)
        return dict(offset=r.get("offset_ms"), conf=r.get("confidence"), status=r.get("status"),
                    flags=r.get("flags", []), spread=r.get("spread_ms"))
    if method == "B":
        import offset_envelope
        r = offset_envelope.compute_offset_envelope(song, video)
        return dict(offset=r.get("offset_ms"), conf=r.get("z"), status=r.get("status"),
                    flags=r.get("flags", []), spread=None)
    import clonehero_video_offset as v1
    tmp = CACHE / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    wav = tmp / f"{run_cache.file_key(video)}_{os.getpid()}.wav"
    try:
        if not v1.extract_audio(video, wav):
            return dict(offset=None, conf=None, status="error", flags=["extract_failed"], spread=None)
        r = v1.compute_offset(song, wav)
        return dict(offset=r.get("offset_ms"), conf=r.get("confidence_ratio"), status=r.get("status"),
                    flags=[], spread=None)
    finally:
        if wav.exists():
            wav.unlink()


def get_result(method, song, video, version, rescore):
    p = _cache_path(method, song, video, version)
    hit = run_cache.read_json(p)
    if hit is not None:
        return hit
    if rescore:
        return dict(offset=None, conf=None, status="not_cached", flags=[], spread=None, time_s=None)
    t = time.time()
    try:
        r = _run_method(method, song, video)
    except Exception as e:  # keep the batch going; errors are not cached
        return dict(offset=None, conf=None, status="error", flags=["exception"], spread=None,
                    time_s=round(time.time() - t, 2), error=str(e)[:200])
    r["time_s"] = round(time.time() - t, 2)
    if r.get("status") != "error":
        run_cache.atomic_write_json(p, r)
    return r


def work(job):
    ver = versions()
    res = {m: get_result(m, job["song"], job["video"], ver[m], job["rescore"]) for m in ("A", "B", "v1")}
    return job, res


def _num(x):
    try:
        return None if x in (None, "") else float(x)
    except ValueError:
        return None


def build_row(job, res):
    A, B, V = res["A"], res["B"], res["v1"]
    row = dict(job["meta"])
    for tag, r in (("A", A), ("B", B), ("v1", V)):
        row[f"{tag}_offset"] = "" if r["offset"] is None else round(r["offset"], 2)
        row[f"{tag}_conf"] = "" if r["conf"] is None else round(r["conf"], 4)
        row[f"{tag}_status"] = r["status"]
        row[f"{tag}_flags"] = "|".join(r.get("flags") or [])
        row[f"{tag}_time_s"] = "" if r.get("time_s") is None else r["time_s"]
    row["A_spread"] = "" if A.get("spread") is None else round(A["spread"], 2)
    a, b = A["offset"], B["offset"]
    row["agree_AB"] = "" if a is None or b is None else int(abs(a - b) <= AGREE_MS)
    ex = _num(job["meta"].get("existing_ini"))
    for tag, r in (("A", A), ("B", B), ("v1", V)):
        row[f"{tag}_minus_existing"] = "" if ex is None or r["offset"] is None else round(r["offset"] - ex, 2)
        t = _num(job["meta"].get("truth_offset"))
        row[f"{tag}_err"] = "" if t is None or r["offset"] is None else round(r["offset"] - t, 2)
    return row


COLS_COMMON = ["A_offset", "A_conf", "A_status", "A_flags", "A_spread", "B_offset", "B_conf", "B_status",
               "B_flags", "v1_offset", "v1_conf", "v1_status", "agree_AB", "A_minus_existing",
               "B_minus_existing", "v1_minus_existing", "A_time_s", "B_time_s", "v1_time_s"]
COLS_SYNTH = ["id", "kind", "degrade", "intro", "expect_match", "expect_flag", "truth_offset", "A_err",
              "B_err", "v1_err", "existing_ini"]
COLS_REAL = ["id", "folder", "video", "song", "existing_ini"]


def synth_jobs(synth_dir, rescore):
    jobs = []
    with open(Path(synth_dir) / "truth.csv", newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            video = str(Path(synth_dir) / r["file"])
            if not (r.get("ref_song") and os.path.exists(video) and os.path.exists(r["ref_song"])):
                continue
            meta = dict(id=r["file"], kind=r["kind"], degrade=r.get("degrade", ""), intro=r.get("intro", ""),
                        expect_match=r.get("expect_match", ""), expect_flag=r.get("expect_flag", ""),
                        truth_offset=r.get("offset_ms", ""), existing_ini="")
            jobs.append(dict(song=r["ref_song"], video=video, meta=meta, rescore=rescore))
    return jobs


def real_jobs(scan_path, rescore):
    jobs = []
    for x in json.loads(Path(scan_path).read_text(encoding="utf-8")):
        if not x.get("video") or not x.get("video_has_audio") or not x.get("song_audio"):
            continue
        if SKIP.search(x["folder"]):
            continue
        folder = Path(x["folder"])
        song, video = folder / x["song_audio"], folder / x["video"]
        if not (song.exists() and video.exists()):
            continue
        ex = (x.get("ini") or {}).get("video_start_time", "")
        meta = dict(id=folder.name, folder=str(folder), video=x["video"], song=x["song_audio"],
                    existing_ini=ex.strip())
        jobs.append(dict(song=str(song), video=str(video), meta=meta, rescore=rescore))
    return jobs


def run_jobs(jobs, workers):
    if not jobs:
        return []
    out = []
    if workers <= 1:
        for i, j in enumerate(jobs, 1):
            out.append(build_row(*work(j)))
            print(f"  {i}/{len(jobs)}", flush=True)
        return out
    with ProcessPoolExecutor(workers) as ex:
        for i, (job, res) in enumerate(ex.map(work, jobs, chunksize=1), 1):
            out.append(build_row(job, res))
            if i % 10 == 0 or i == len(jobs):
                print(f"  {i}/{len(jobs)}", flush=True)
    return out


def write_csv(path, cols, rows):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ------------------------------------------------------------------ summary
def _pct(vals, q):
    s = sorted(vals)
    if not s:
        return None
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def _dist(vals):
    if not vals:
        return "n=0"
    return f"n={len(vals)} median={_pct(vals, .5):.1f} p95={_pct(vals, .95):.1f} max={max(vals):.1f}"


def _errs(rows, tag):
    return [abs(float(r[f"{tag}_err"])) for r in rows if _num(r.get(f"{tag}_err")) is not None]


def _sign(r):
    t = _num(r.get("truth_offset"))
    return "negative" if t is not None and t < 0 else "zero" if t == 0 else "positive"


TARGET_KINDS = ("clean", "codec", "level", "bandpass")


def _song_index(rid):
    m = re.search(r"(?:^|/)(?:neg__)?s(\d\d)_", str(rid).replace("\\", "/"))
    return int(m.group(1)) if m else -1


def split_metrics(rows):
    """T8 acceptance-bar metrics for one split of the synthetic set."""
    pos = [r for r in rows if str(r.get("expect_match")) == "1"]
    neg = [r for r in rows if str(r.get("expect_match")) == "0"]
    tgt = [r for r in pos if r["kind"] in TARGET_KINDS]
    exact = [r for r in tgt if _num(r["A_err"]) is not None and abs(float(r["A_err"])) <= 5]
    acc = [r for r in tgt if r["A_status"] == "ok"]
    acc_all = [r for r in pos if r["A_status"] == "ok"]
    in50 = [r for r in acc_all if abs(float(r["A_err"])) <= 50]
    agree = [r for r in acc_all if str(r["agree_AB"]) == "1"]
    bad = [r for r in neg if r["A_status"] == "ok"]
    f = lambda a, b: f"{a}/{b} ({100 * a / max(1, b):.1f}%)"
    return [f"| A within 5 ms (clean/codec/level/bandpass) | {f(len(exact), len(tgt))} |",
            f"| A accepted (status ok), clean/codec/level/bandpass | {f(len(acc), len(tgt))} |",
            f"| accepted (all positive kinds) within 50 ms | {f(len(in50), len(acc_all))} |",
            f"| accepted (all positive kinds) max abs err ms | "
            f"{max((abs(float(r['A_err'])) for r in acc_all), default=0):.1f} |",
            f"| accepted rows where B agrees (<= 30 ms) | {f(len(agree), len(acc_all))} |",
            f"| negatives accepted | {len(bad)}/{len(neg)} |"]


def _split_table(synth):
    """T8 tune/held-out comparison: the split_metrics() rows side by side."""
    L = ["### T8 split by song (constants tuned on even song index only; odd = held out)", "",
         "| metric | tune (even songs) | held out (odd songs) |", "|---|---|---|"]
    ev = split_metrics([r for r in synth if _song_index(r["id"]) % 2 == 0])
    od = split_metrics([r for r in synth if _song_index(r["id"]) % 2 == 1])
    for a, b in zip(ev, od):
        name, va = a.strip("|").split("|")[0].strip(), a.strip("|").split("|")[1].strip()
        L.append(f"| {name} | {va} | {b.strip('|').split('|')[1].strip()} |")
    return L


def _error_tables(pos):
    """|error| distributions by degradation class and by offset sign, for each method."""
    L = ["### |error| by class (positives with a computed offset)", "",
         "| class | method | distribution |", "|---|---|---|"]
    for k in sorted({r["kind"] for r in pos}):
        sub = [r for r in pos if r["kind"] == k]
        L += [f"| {k} | {t} | {_dist(_errs(sub, t))} |" for t in ("A", "B", "v1")]
    L += ["", "### |error| by offset sign", "", "| sign | method | distribution |", "|---|---|---|"]
    for s in ("negative", "zero", "positive"):
        sub = [r for r in pos if _sign(r) == s]
        L += [f"| {s} | {t} | {_dist(_errs(sub, t))} |" for t in ("A", "B", "v1")]
    return L


def _passing(rows, t):
    return sum(1 for r in rows if (_num(r["A_conf"]) or 0) >= t and r["A_offset"] != "")


def _threshold_table(pos, neg):
    """Method A accept rate at each confidence threshold, positives vs negatives."""
    acc = [r for r in pos if r["A_status"] == "ok"]
    L = [f"Method A status `ok` on positives: {len(acc)}/{len(pos)}; |err| among accepted: {_dist(_errs(acc, 'A'))}", "",
         "### Accept rate by method A confidence threshold", "",
         "| conf >= | positives passing | negatives passing |", "|---|---|---|"]
    for t in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9):
        p, n = _passing(pos, t), _passing(neg, t)
        L.append(f"| {t:.2f} | {p}/{len(pos)} ({100 * p / max(1, len(pos)):.1f}%) | {n}/{len(neg)} |")
    return L


def _false_accepts_and_flags(pos, neg):
    """Negatives wrongly accepted, and how often the edit/drift flags fired where expected."""
    bad = [r for r in neg if r["A_status"] == "ok"]
    badAB = [r for r in bad if str(r["agree_AB"]) == "1"]
    L = [f"Negatives wrongly accepted by A (status ok): {len(bad)}/{len(neg)}; also agreed by B: {len(badAB)}"]
    L += [f"- {r['id']} A={r['A_offset']} conf={r['A_conf']} B={r['B_offset']}" for r in bad[:15]]
    L += ["", "### Structural flags", ""]
    for flag in ("edit_suspected", "drift_suspected"):
        sub = [r for r in pos if r["expect_flag"] == flag]
        hit = sum(1 for r in sub if flag in r["A_flags"].split("|"))
        L.append(f"- {flag}: flagged {hit}/{len(sub)}")
    return L


def _synthetic_section(synth):
    pos = [r for r in synth if str(r.get("expect_match")) == "1"]
    neg = [r for r in synth if str(r.get("expect_match")) == "0"]
    return ([f"## Synthetic ({len(pos)} positives, {len(neg)} negatives)", ""] + _split_table(synth)
            + [""] + _error_tables(pos) + [""] + _threshold_table(pos, neg)
            + [""] + _false_accepts_and_flags(pos, neg) + [""])


def _agreement_row(real, name, fa, fb):
    d = [abs(_num(r[fa]) - _num(r[fb])) for r in real if _num(r[fa]) is not None and _num(r[fb]) is not None]
    cells = [f"{sum(x <= th for x in d)}/{len(d)}" for th in (20, 50, 250)]
    return f"| {name} | {len(d)} | " + " | ".join(cells) + " |"


def _existing_row(real, tag):
    d = [r for r in real if _num(r["existing_ini"]) is not None and _num(r[f"{tag}_offset"]) is not None]
    cells = [f"{sum(abs(float(r[f'{tag}_minus_existing'])) <= th for r in d)}/{len(d)}" for th in (20, 50, 250)]
    return f"| {tag} vs existing | {len(d)} | " + " | ".join(cells) + " |"


def _real_section(real):
    L = [f"## Real library ({len(real)} videos with audio and song audio)", "",
         "Agreement within threshold (rows where both values exist):", "",
         "| pair | n | <=20 ms | <=50 ms | <=250 ms |", "|---|---|---|---|---|",
         _agreement_row(real, "A vs B", "A_offset", "B_offset")]
    L += [_existing_row(real, tag) for tag in ("A", "B", "v1")]
    a_ok = [r for r in real if r["A_status"] == "ok"]
    L += ["", "A status counts: " + ", ".join(f"{k}={sum(r['A_status'] == k for r in real)}"
                                              for k in sorted({r['A_status'] for r in real})),
          f"A-accepted with B agreement: {sum(str(r["agree_AB"]) == "1" for r in a_ok)}/{len(a_ok)}"]
    dis = [r for r in a_ok if str(r["agree_AB"]) == "0"]
    L.append(f"A-accepted but disagreeing with B: {len(dis)}")
    L += [f"- {r['id']} A={r['A_offset']} B={r['B_offset']}" for r in dis[:15]]
    L.append("")
    return L


def summarize(synth, real):
    L = ["# Offset evaluation summary", "", "Generated by tools/eval_offset.py. Offsets in ms; error = computed - truth.", ""]
    if synth:
        L += _synthetic_section(synth)
    if real:
        L += _real_section(real)
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", choices=["synth", "real"])
    ap.add_argument("--limit", type=int)
    ap.add_argument("--rescore", action="store_true", help="read cache only; no recompute")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--synth-dir", default=str(ROOT / ".cache" / "synth"))
    ap.add_argument("--scan", default=str(ROOT / ".cache" / "library_scan.json"))
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    out = Path(a.out)
    synth = real = None
    if a.only != "real":
        if (Path(a.synth_dir) / "truth.csv").exists():
            jobs = synth_jobs(a.synth_dir, a.rescore)[: a.limit]
            print(f"synthetic jobs: {len(jobs)}", flush=True)
            synth = run_jobs(jobs, a.workers)
            write_csv(out / "offset_synth.csv", COLS_SYNTH + COLS_COMMON, synth)
        else:
            print(f"no truth.csv in {a.synth_dir}; skipping synthetic", flush=True)
    if a.only != "synth":
        jobs = real_jobs(a.scan, a.rescore)[: a.limit]
        print(f"real jobs: {len(jobs)}", flush=True)
        real = run_jobs(jobs, a.workers)
        write_csv(out / "offset_real.csv", COLS_REAL + COLS_COMMON, real)
    # summary uses whatever CSVs exist so a partial (--only) run keeps the other half
    def load(name):
        p = out / name
        if not p.exists():
            return None
        with open(p, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    text = summarize(load("offset_synth.csv"), load("offset_real.csv"))
    (out / "offset_summary.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
