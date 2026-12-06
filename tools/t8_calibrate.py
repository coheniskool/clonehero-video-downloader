"""T8 calibration harness: cache per-file features once, then re-run methods A/B from features.

Features (A onset envelope + frame power at 16 kHz, B 1 kHz envelope) are cached per audio file in
.cache/t8/feat/ so constants can be swept in seconds. Songs are split by song index: even = tune,
odd = held out (negatives are assigned by the song in the *video*).

Usage: python tools/t8_calibrate.py [--truth .cache/t8/synth/truth.csv] [--workers 4] [--real]
"""
import argparse, csv, json, math, re, sys, zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import offset_v2 as A  # noqa: E402
import offset_envelope as B  # noqa: E402

FEAT = ROOT / ".cache" / "t8" / "feat"


def _key(path, role):
    p = Path(path)
    st = p.stat()
    return f"{role}_{zlib.crc32(f'{p.resolve()}|{st.st_size}|{int(st.st_mtime)}|f2'.encode()):08x}"


def file_features(job):
    """job = (path, role) role in {song, video}. Writes npz; returns path."""
    path, role = job
    out = FEAT / f"{_key(path, role)}.npz"
    if out.exists():
        return str(out)
    if role == "song":
        y, dur = A.decode_reference(path, A.SR)
        y8, _ = A.decode_reference(path, B.SR_B)
    else:
        y = A.decode_pcm(path, A.SR)
        y8 = A.decode_pcm(path, B.SR_B)
        dur = A.probe_duration(path) or len(y) / A.SR
    d = dict(len_s=len(y) / A.SR, dur=dur, rms_db=A._rms_dbfs(y), benv=B.envelope_1k(y8, B.SR_B).astype(np.float32),
             rms8=A._rms_dbfs(y8))
    if len(y) >= 2 * A.SR and d["rms_db"] > -200:
        d["env"] = A.onset_envelope(y, A.SR).astype(np.float32)
        d["pow"] = A._frame_power(y, A.SR).astype(np.float32)
    FEAT.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.npz")
    np.savez(tmp, **d)
    tmp.replace(out)
    return str(out)


def _safe_features(job):
    try:
        return file_features(job)
    except Exception as e:  # reported, not fatal; the pair is then skipped
        print(f"  feature error {job}: {str(e)[:160]}", flush=True)
        return None


def load(path, role):
    z = np.load(FEAT / f"{_key(path, role)}.npz")
    return {k: z[k] for k in z.files}


def run_pair(song, video):
    s, v = load(song, "song"), load(video, "video")
    f = dict(song_len_s=float(s["len_s"]), video_len_s=float(v["len_s"]), video_rms_db=float(v["rms_db"]),
             song_env=s["env"].astype(np.float64) if "env" in s else None,
             video_env=v["env"].astype(np.float64) if "env" in v else None,
             song_pow=s["pow"].astype(np.float64) if "pow" in s else None)
    if f["video_env"] is None and f["video_rms_db"] >= A.SILENT_RMS_DBFS:
        f["song_env"] = None
    ra = A.estimate_from_features(f, float(s["dur"]), float(v["dur"]))
    if float(v["rms8"]) < B.SILENT_RMS_DBFS:
        rb = dict(offset_ms=None, z=0.0, status="silent_video")
    else:
        rb = B.estimate_from_envelopes(s["benv"].astype(np.float64), v["benv"].astype(np.float64),
                                       float(s["dur"]), float(v["dur"]))
    return ra, rb


def song_index(file):
    m = re.search(r"(?:^|/)(?:neg__)?s(\d\d)_", file.replace("\\", "/"))
    return int(m.group(1)) if m else -1


def synth_rows(truth):
    tdir = Path(truth).parent
    rows = []
    for r in csv.DictReader(open(truth, newline="", encoding="utf-8")):
        r["video"] = str(tdir / r["file"])
        r["si"] = song_index(r["file"])
        rows.append(r)
    return rows


def ensure_features(pairs, workers):
    jobs = sorted({(s, "song") for s, _ in pairs} | {(v, "video") for _, v in pairs})
    todo = [j for j in jobs if not (FEAT / f"{_key(*j)}.npz").exists()]
    print(f"features: {len(jobs)} files, {len(todo)} to compute", flush=True)
    if todo:
        with ProcessPoolExecutor(workers) as ex:
            for i, _ in enumerate(ex.map(_safe_features, todo, chunksize=1), 1):
                if i % 25 == 0:
                    print(f"  {i}/{len(todo)}", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", default=str(ROOT / ".cache" / "t8" / "synth" / "truth.csv"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--features-only", action="store_true")
    ap.add_argument("--real", action="store_true", help="real library pairs (eval_offset.real_jobs) instead")
    ap.add_argument("--out", default=str(ROOT / ".cache" / "t8" / "synth_results.json"))
    a = ap.parse_args(argv)
    if a.real:
        sys.path.insert(0, str(ROOT / "tools"))
        import eval_offset
        rows = []
        for j in eval_offset.real_jobs(ROOT / ".cache" / "library_scan.json", False):
            rows.append(dict(j["meta"], file=j["meta"]["id"], kind="real", si=-1, offset_ms="", expect_match="",
                             expect_flag="", ref_song=j["song"], video=j["video"]))
        if a.out.endswith("synth_results.json"):
            a.out = str(ROOT / ".cache" / "t8" / "real_results.json")
    else:
        rows = synth_rows(a.truth)
    ensure_features([(r["ref_song"], r["video"]) for r in rows], a.workers)
    if a.features_only:
        return
    res = []
    for r in rows:
        ra, rb = run_pair(r["ref_song"], r["video"])
        res.append(dict(file=r["file"], kind=r["kind"], si=r["si"], truth=r["offset_ms"],
                        expect_match=r["expect_match"], expect_flag=r["expect_flag"],
                        existing=r.get("existing_ini", ""), song=r["ref_song"], video=r["video"],
                        A={k: ra.get(k) for k in ("offset_ms", "confidence", "status", "flags", "spread_ms",
                                                  "n_valid", "n_cluster", "n_windows")},
                        Aw=[{k: w[k] for k in ("t_s", "valid", "lag_ms", "rho", "margin")} for w in ra["windows"]],
                        B={k: rb.get(k) for k in ("offset_ms", "z", "status")}))
    Path(a.out).write_text(json.dumps(res), encoding="utf-8")
    print(f"wrote {len(res)} results -> {a.out}")


if __name__ == "__main__":
    main()
