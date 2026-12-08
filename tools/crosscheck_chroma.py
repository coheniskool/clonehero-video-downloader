"""Independent cross-check of the offset estimate (SPEC-video-sync step 4).

A third method with features unlike method A (onset envelope) and B (1 kHz amplitude envelope):
chroma (STFT, hop 512 @ 22.05 kHz = 23.2 ms) cross-correlation on a few ~30 s windows, sub-hop
parabolic refinement, reference = sum of all song stems (offset_v2.decode_reference).
Deliberately NOT tuned to agree with A.

Sign: lag L = song time t is heard at video time t + L; video_start_time = L in ms
(positive = skip into the video), identical to offset_v2.

Usage: python tools/crosscheck_chroma.py [--n-ok 40] [--n-diff 15] [--seed 0] [--workers 3]
Reads method A results from the cache only (never recomputes, never writes there).
Outputs: research/eval/crosscheck_chroma.csv, crosscheck_summary.md
"""
import argparse, csv, json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

SR = 22050
HOP = 512
N_FFT = 4096
HOP_S = HOP / SR
WIN_S = 30.0
N_WINDOWS = 5
LAG_MIN_S = -30.0
LAG_MAX_S = 60.0
CLUSTER_TOL_S = 0.060
MIN_NCC = 0.15


def chroma(y, sr=SR):
    import librosa
    c = librosa.feature.chroma_stft(y=y, sr=sr, n_fft=N_FFT, hop_length=HOP).astype(np.float64)
    n = np.linalg.norm(c, axis=0, keepdims=True)
    return c / np.maximum(n, 1e-9)           # 12 x frames, unit-norm per frame


def _parabolic(v, i):
    if 0 < i < len(v) - 1:
        a, b, c = v[i - 1], v[i], v[i + 1]
        d = a - 2 * b + c
        if d < 0:
            return i + 0.5 * (a - c) / d
    return float(i)


def window_lag(cs, cv, s0, nwin, lag_lo_f, lag_hi_f):
    """Lag (frames, fractional) and NCC peak for song-chroma window [s0, s0+nwin) against cv.
    Returns None if the window cannot be evaluated."""
    w = cs[:, s0:s0 + nwin]
    w = w - w.mean(axis=1, keepdims=True)
    wn = np.linalg.norm(w)
    if wn < 1e-6:
        return None
    v0 = max(0, s0 + lag_lo_f)
    v1 = min(cv.shape[1], s0 + nwin + lag_hi_f)
    if v1 - v0 < nwin + 4:
        return None
    seg = cv[:, v0:v1]
    seg = seg - seg.mean(axis=1, keepdims=True)
    n = seg.shape[1] + nwin
    nfft = 1 << (n - 1).bit_length()
    X = np.fft.rfft(seg, nfft, axis=1)
    W = np.fft.rfft(w, nfft, axis=1)
    cc = np.fft.irfft(X * np.conj(W), nfft, axis=1)[:, :seg.shape[1] - nwin + 1].sum(axis=0)
    e = np.cumsum(np.concatenate([[0.0], (seg ** 2).sum(axis=0)]))
    en = np.sqrt(np.maximum(e[nwin:nwin + len(cc)] - e[:len(cc)], 1e-12))
    ncc = cc / (wn * en)
    i = int(np.argmax(ncc))
    lag_f = _parabolic(ncc, i) + v0 - s0
    return lag_f, float(ncc[i])


def estimate_chroma(song, video, sr=SR, song_dur=None):
    """In-memory estimate. Returns dict(offset_ms, n_windows, n_agree, ncc, status, lags_ms)."""
    cs, cv = chroma(song, sr), chroma(video, sr)
    nwin = int(WIN_S / HOP_S)
    nfr = cs.shape[1]
    lo, hi = int(LAG_MIN_S / HOP_S), int(LAG_MAX_S / HOP_S)
    if nfr < nwin + 2:
        nwin = max(nfr // 2, 8)
    starts = np.linspace(0.10 * nfr, max(0.90 * nfr - nwin, 0.10 * nfr), N_WINDOWS).astype(int)
    res = []
    for s0 in starts:
        r = window_lag(cs, cv, int(s0), nwin, lo, hi)
        if r is not None:
            res.append((r[0] * HOP_S, r[1]))
    good = [(l, q) for l, q in res if q >= MIN_NCC]
    out = dict(offset_ms=None, n_windows=len(res), n_agree=0, ncc=None, status="no_match",
               lags_ms=[round(l * 1000, 1) for l, _ in res])
    if not good:
        return out
    lags = np.array([l for l, _ in good])
    q = np.array([q for _, q in good])
    best, members = 0, None
    for l in lags:                           # largest cluster within tolerance, ties -> higher mean NCC
        m = np.abs(lags - l) <= CLUSTER_TOL_S
        score = (m.sum(), q[m].mean())
        if members is None or score > best:
            best, members = score, m
    out.update(offset_ms=float(np.median(lags[members]) * 1000), n_agree=int(members.sum()),
               ncc=float(q[members].mean()), status="ok" if members.sum() >= 2 else "weak")
    return out


def compute_chroma_offset(song_path, video_path):
    import offset_v2 as o2
    try:
        if not o2.has_audio_stream(video_path):
            return dict(offset_ms=None, status="silent_video", n_windows=0, n_agree=0, ncc=None, lags_ms=[])
        song, sd = o2.decode_reference(song_path, SR)
        video = o2.decode_pcm(video_path, SR)
        return estimate_chroma(song, video, SR, sd)
    except Exception as e:
        return dict(offset_ms=None, status="error", error=str(e)[:200], n_windows=0, n_agree=0, ncc=None,
                    lags_ms=[])


# ------------------------------------------------------------------ evaluation driver
def pick_sample(n_ok, n_diff, seed):
    import random
    import eval_offset as ev
    ver = ev.versions()
    jobs = ev.real_jobs(ROOT / ".cache" / "library_scan.json", True)
    rows = []
    for j in jobs:
        a = ev.get_result("A", j["song"], j["video"], ver["A"], True)    # cache read only
        if a["status"] != "ok" or a["offset"] is None:
            continue
        ex = j["meta"]["existing_ini"]
        try:
            ex = float(ex)
        except ValueError:
            ex = None
        rows.append(dict(id=j["meta"]["id"], song=j["song"], video=j["video"], A_offset=a["offset"],
                         A_conf=a["conf"], existing=ex))
    rows.sort(key=lambda r: r["id"])
    rng = random.Random(seed)
    diff = [r for r in rows if r["existing"] is not None and abs(r["A_offset"] - r["existing"]) > 50]
    rng.shuffle(diff)
    diff = diff[:n_diff]
    for r in diff:
        r["group"] = "A_ok_differs_from_ini"
    taken = {r["id"] for r in diff}
    rest = [r for r in rows if r["id"] not in taken]
    rng.shuffle(rest)
    ok = rest[:n_ok]
    for r in ok:
        r["group"] = "A_ok"
    return ok + diff, len(rows)


def _work(r):
    return r, compute_chroma_offset(r["song"], r["video"])


def run(n_ok, n_diff, seed, workers):
    sample, n_total_ok = pick_sample(n_ok, n_diff, seed)
    out = []
    with ProcessPoolExecutor(workers) as ex:
        for r, c in ex.map(_work, sample, chunksize=1):
            co = c["offset_ms"]
            out.append(dict(
                id=r["id"], group=r["group"], A_offset=round(r["A_offset"], 2), A_conf=r["A_conf"],
                chroma_offset=None if co is None else round(co, 2), chroma_status=c["status"],
                chroma_ncc=None if c["ncc"] is None else round(c["ncc"], 3),
                chroma_agree_windows=f'{c["n_agree"]}/{c["n_windows"]}',
                chroma_lags_ms="|".join(str(x) for x in c["lags_ms"]),
                existing_ini=r["existing"],
                abs_A_chroma=None if co is None else round(abs(r["A_offset"] - co), 2),
                A_minus_ini=None if r["existing"] is None else round(r["A_offset"] - r["existing"], 2),
                chroma_minus_ini=None if (r["existing"] is None or co is None) else round(co - r["existing"], 2)))
            print(f"  {len(out)}/{len(sample)} {r['id'][:50]}", flush=True)
    return out, n_total_ok


def summarize(rows, n_total_ok):
    def block(rs, title):
        valid = [r for r in rs if r["abs_A_chroma"] is not None]
        lines = [f"### {title}", f"- rows {len(rs)}, chroma produced an offset on {len(valid)}"]
        for t in (30, 60, 100):
            k = sum(1 for r in valid if r["abs_A_chroma"] <= t)
            lines.append(f"- |A-chroma| <= {t} ms: {k}/{len(rs)} rows ({k}/{len(valid)} of those with a chroma value)")
        if valid:
            d = np.array([r["abs_A_chroma"] for r in valid])
            lines.append(f"- median |A-chroma| {np.median(d):.1f} ms, p90 {np.percentile(d, 90):.1f} ms")
        return lines
    md = ["# Chroma cross-check of method A", "",
          "Method: STFT chroma (hop 23.2 ms), 5 windows x 30 s, NCC with parabolic refinement, reference = sum of all",
          f"stems. Not tuned to agree with A. A-accepted pairs available in cache: {n_total_ok}.", ""]
    md += block(rows, "All sampled rows") + [""]
    md += block([r for r in rows if r["group"] == "A_ok"], "Group A_ok (random A-accepted)") + [""]
    md += block([r for r in rows if r["group"] != "A_ok"], "Group A_ok_differs_from_ini (A vs ini > 50 ms)") + [""]
    bad = [r for r in rows if r["abs_A_chroma"] is None or r["abs_A_chroma"] > 100]
    md += [f"## Disagreements > 100 ms or no chroma result ({len(bad)})", "",
           "| id | group | A | chroma | ini | chroma windows (ms) | ncc |", "|---|---|---|---|---|---|---|"]
    for r in bad:
        md.append(f"| {r['id'][:45]} | {r['group']} | {r['A_offset']} | {r['chroma_offset']} | {r['existing_ini']} "
                  f"| {r['chroma_lags_ms']} | {r['chroma_ncc']} |")
    md += ["", "## Likely reasons (manual inspection)", "", "REASONS_PLACEHOLDER", ""]
    return "\n".join(md)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-ok", type=int, default=40)
    ap.add_argument("--n-diff", type=int, default=15)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    a = ap.parse_args(argv)
    rows, n_total = run(a.n_ok, a.n_diff, a.seed, a.workers)
    outdir = ROOT / "research" / "eval"
    outdir.mkdir(parents=True, exist_ok=True)
    with open(outdir / "crosscheck_chroma.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    (outdir / "crosscheck_summary.md").write_text(summarize(rows, n_total), encoding="utf-8")
    print(f"wrote {len(rows)} rows")


if __name__ == "__main__":
    main()
