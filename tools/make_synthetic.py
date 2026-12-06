"""Synthetic ground-truth corpus for video-sync evaluation (SPEC-video-sync C1 / T6).

Reads real songs (read-only) from the library via .cache/library_scan.json and writes video-like files
(tiny black video + known-offset audio) into .cache/synth/ plus truth.csv.

Offset convention: offset_ms > 0 means the video's audio is the song DELAYED by that much (an intro was
prepended); offset_ms < 0 means the video starts that far INTO the song. So "intro +4321" => offset +4321.

Source audio is the full Clone Hero mix: song.ogg plus its sibling stems (guitar, rhythm, drums_N, vocals,
keys, bass ...), summed exactly as offset_v2.reference_stems/decode_reference do. (T8 fix: until v2.1 only song.ogg
was used, which in a multitrack chart is the backing stem alone, often digital silence for most of the song, so
many "videos" were silent or near-silent.)
Because only the first --max-dur seconds are used, the matching reference (that same clipped mix) is written to
refs/<id>.flac and is what truth.csv names as ref_song; otherwise the reference would be minutes longer than the
"video", which no real video is (T8 fix: song_dur-based lag bounds and window placement assume the video holds the
whole song).

Resumable (existing outputs are skipped), deterministic (seeded; per-variant RNG derived from seed + name).
Usage: python tools/make_synthetic.py [--songs 20] [--out .cache/synth] [--seed 1234] [--max-dur 120]
       [--selection PATH]  (reuse an existing selection.json)
"""
import argparse, csv, json, os, subprocess, sys, zlib
from pathlib import Path
import numpy as np

SR = 44100
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import offset_v2  # noqa: E402  (reference_stems: which files make up the mix)
OFFSETS = [-5000, -1234, -37, 0, 13, 250, 4321, 30000, 95000]
DEGRADES = ["aac96", "opus64", "bandpass", "gain-10", "noise10", "overlay-12"]
KIND = {"aac96": "codec", "opus64": "codec", "bandpass": "bandpass", "gain-10": "level",
        "noise10": "noise", "overlay-12": "overlay"}
INTROS = ["silence", "song", "noise"]
CLASSES = ["quiet", "dense_rock", "vocal", "electronic"]
FIELDS = ["file", "kind", "offset_ms", "degrade", "intro", "tail_trunc_s", "ref_song", "ref_class",
          "other_song", "expect_match", "expect_flag", "seed"]


def log(*a):
    print(*a, flush=True)


def decode(path, max_dur=None):
    cmd = ["ffmpeg", "-v", "error", "-i", str(path)]
    if max_dur:
        cmd += ["-t", str(max_dur)]
    cmd += ["-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(f"decode failed: {path}: {r.stderr[-200:]!r}")
    return np.frombuffer(r.stdout, dtype="<f4").reshape(-1, 2).copy()


def decode_mix(path, max_dur=None):
    """Sum of the song's stems (offset_v2.reference_stems), scaled down only if the sum would clip."""
    parts = [decode(p, max_dur) for p in offset_v2.reference_stems(path)]
    n = max(len(x) for x in parts)
    mix = np.zeros((n, 2), np.float32)
    for x in parts:
        mix[: len(x)] += x
    peak = float(np.abs(mix).max()) if n else 0.0
    return mix / np.float32(peak) if peak > 1.0 else mix


def write_ref(x, path):
    """Lossless 24-bit FLAC of the (clipped) reference mix."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".part")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
           "-c:a", "flac", "-sample_fmt", "s32", "-f", "flac", str(tmp)]
    r = subprocess.run(cmd, input=np.clip(x, -1, 1).astype("<f4").tobytes(), capture_output=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"ref encode failed: {r.stderr[-300:]!r}")
    os.replace(tmp, path)


def pink_noise(n, rng):
    w = rng.standard_normal((n, 2))
    f = np.fft.rfft(w, axis=0)
    k = np.arange(f.shape[0], dtype=np.float64)
    k[0] = 1.0
    f /= np.sqrt(k)[:, None]
    out = np.fft.irfft(f, n=n, axis=0)
    return (out / (np.sqrt(np.mean(out ** 2)) + 1e-12)).astype(np.float32)


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) + 1e-12


def make_intro(kind, n, other, rng):
    if kind == "silence":
        return np.zeros((n, 2), np.float32)
    if kind == "noise":
        return pink_noise(n, rng) * np.float32(0.1)
    seg = other[: min(10 * SR, n)]
    return np.concatenate([seg, np.zeros((n - len(seg), 2), np.float32)])


def apply_offset(x, off_ms, intro, other, rng):
    n = int(round(abs(off_ms) * SR / 1000))
    if off_ms > 0:
        return np.concatenate([make_intro(intro, n, other, rng), x])
    if off_ms < 0:
        if n >= len(x) - SR:
            raise ValueError("negative offset longer than song")
        return x[n:]
    return x


def degrade_audio(x, deg, other, rng):
    """Return (audio, codec, afilter). Lossy codecs/filters are applied by ffmpeg at encode time."""
    if deg == "gain-10":
        return x * np.float32(10 ** (-10 / 20)), "aac192", ""
    if deg == "noise10":
        nz = pink_noise(len(x), rng) * np.float32(rms(x) / 10 ** (10 / 20))
        return x + nz, "aac192", ""
    if deg == "overlay-12":
        o = np.resize(other, (len(x), 2)) if len(other) < len(x) else other[: len(x)]
        o = o * np.float32(rms(x) * 10 ** (-12 / 20) / rms(o))
        return x + o, "aac192", ""
    if deg == "bandpass":
        return x, "aac192", "highpass=f=200,lowpass=f=4000"
    return x, deg, ""


def encode(x, out_path, codec, afilter=""):
    x = np.clip(x, -1.0, 1.0).astype("<f4")
    dur = len(x) / SR
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
           "-f", "lavfi", "-i", "color=c=black:s=160x90:r=5", "-t", f"{dur:.3f}",
           "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    if afilter:
        cmd += ["-af", afilter]
    if codec == "opus64":
        cmd += ["-c:a", "libopus", "-b:a", "64k", "-f", "matroska"]
    elif codec == "aac96":
        cmd += ["-c:a", "aac", "-b:a", "96k", "-f", "mp4"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-f", "mp4"]
    tmp = Path(str(out_path) + ".part")
    r = subprocess.run(cmd + [str(tmp)], input=x.tobytes(), capture_output=True)
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"encode failed: {r.stderr[-300:]!r}")
    os.replace(tmp, out_path)


def vrng(seed, name):
    return np.random.default_rng([seed, zlib.crc32(name.encode())])


def ext_for(deg):
    return "mkv" if deg == "opus64" else "mp4"


def plan_variants(songs, seed, offsets=OFFSETS, degrades=DEGRADES):
    """Deterministic list of variant specs (no audio work)."""
    specs = []
    for si, s in enumerate(songs):
        other_i = (si + 1) % len(songs) if len(songs) > 1 else si
        prng = np.random.default_rng([seed, si, 7])
        for oi, off in enumerate(offsets):
            specs.append(dict(si=si, other=other_i, kind="clean", off=off, deg="", intro=INTROS[oi % 3],
                              name=f"{s['id']}__off{off}__clean"))
        for di, deg in enumerate(degrades):
            pick = prng.choice(len(offsets), size=min(3, len(offsets)), replace=False)
            for oi in sorted(pick):
                off = offsets[oi]
                specs.append(dict(si=si, other=other_i, kind=KIND[deg], off=off, deg=deg,
                                  intro=INTROS[(oi + di) % 3], name=f"{s['id']}__off{off}__{deg}"))
        specs.append(dict(si=si, other=other_i, kind="edit", off=0, deg="edit", intro="silence",
                          name=f"{s['id']}__off0__edit"))
        specs.append(dict(si=si, other=other_i, kind="drift", off=0, deg="drift", intro="silence",
                          name=f"{s['id']}__off0__drift"))
    return specs


def build_variant(spec, base, other, seed):
    rng = vrng(seed, spec["name"])
    deg = spec["deg"]
    x = base
    if deg == "edit":
        mid = len(x) // 2
        cut = min(3 * SR, len(x) // 4)
        x = np.concatenate([x[:mid], x[mid + cut:]])
    x = apply_offset(x, spec["off"], spec["intro"], other, rng)
    tail = 0.0
    if deg != "drift":
        tail = round(float(rng.uniform(0, 10)), 3)
        tail = min(tail, 0.3 * len(x) / SR)
        x = x[: len(x) - int(tail * SR)]
    codec, af = "aac192", ""
    if deg == "drift":
        af = "atempo=1.002"
    elif deg not in ("", "edit"):
        x, codec, af = degrade_audio(x, deg, other, rng)
    return x, codec, af, tail


def load_pool(scan_path):
    d = json.loads(Path(scan_path).read_text(encoding="utf-8"))
    pool = []
    for e in d:
        sa, folder = e.get("song_audio"), e.get("folder")
        if not (e.get("video") and sa and sa.lower().endswith((".ogg", ".mp3")) and e.get("video_has_audio")):
            continue
        if not (e.get("song_dur") and e["song_dur"] >= 45):
            continue
        p = Path(folder) / sa
        if p.exists():
            pool.append(dict(folder=folder, path=str(p), dur=e["song_dur"], ini=e.get("ini", {})))
    return pool


def features(path):
    x = decode(path, 60).mean(axis=1)
    n = (len(x) // 4096) * 4096
    fr = x[:n].reshape(-1, 4096)
    spec = np.abs(np.fft.rfft(fr * np.hanning(4096), axis=1)).mean(axis=0)
    cent = float((spec * np.arange(len(spec))).sum() / (spec.sum() + 1e-12) * SR / 4096)
    return dict(rms_db=float(20 * np.log10(rms(x))), centroid=cent)


def select_songs(pool, n, seed, out_dir):
    """Stratify by loudness/brightness proxies: quiet, dense_rock, vocal (mid-loudness), electronic (bright)."""
    cache = out_dir / "selection.json"
    if cache.exists():
        sel = json.loads(cache.read_text(encoding="utf-8"))
        if sel.get("seed") == seed and sel.get("n") == n:
            return sel["songs"]
    rng = np.random.default_rng([seed, 1])
    idx = rng.permutation(len(pool))[: max(n, min(len(pool), 4 * n, 80))]
    cands = []
    for i in idx:
        try:
            cands.append({**pool[i], **features(pool[i]["path"])})
        except Exception as ex:
            log("skip", pool[i]["path"], ex)
    n = min(n, len(cands))
    left = list(cands)
    cmed = float(np.median([c["centroid"] for c in cands]))
    rmed = float(np.median([c["rms_db"] for c in cands]))
    keys = {"quiet": lambda c: c["rms_db"],
            "dense_rock": lambda c: -c["rms_db"] if c["centroid"] <= cmed else 1e9,
            "electronic": lambda c: -c["centroid"],
            "vocal": lambda c: abs(c["rms_db"] - rmed)}
    chosen = []
    while len(chosen) < n and left:
        cls = CLASSES[len(chosen) % 4]
        best = min(left, key=keys[cls])
        left.remove(best)
        chosen.append({**best, "cls": cls})
    for i, c in enumerate(chosen):
        c["id"] = f"s{i:02d}_{zlib.crc32(c['folder'].encode()):08x}"
    cache.write_text(json.dumps({"seed": seed, "n": n, "songs": chosen}, indent=1), encoding="utf-8")
    return chosen


def build_corpus(songs, pool, out_dir, seed=1234, max_dur=120, neg_pairs=200, offsets=OFFSETS, degrades=DEGRADES,
                 shard=None):
    """shard=(k, n): only build songs with index % n == k (parallel runs); a final unsharded run then
    skips every existing file and writes the complete truth."""
    out_dir = Path(out_dir)
    (out_dir / "videos").mkdir(parents=True, exist_ok=True)
    tail_cache = out_dir / ("tails.json" if shard is None else f"tails.shard{shard[0]}.json")
    tails = {}
    for tc in sorted(out_dir.glob("tails*.json")):
        tails.update(json.loads(tc.read_text()))
    rows, neg_rows, made, skipped = [], [], 0, 0
    cache = {}

    def audio(i):
        if i not in cache:
            if len(cache) > 3:
                cache.clear()
            cache[i] = decode_mix(songs[i]["path"], max_dur)
        return cache[i]

    refs = {}
    def mine(i):
        return shard is None or i % shard[1] == shard[0]

    for i, s in enumerate(songs):   # reference = exactly the audio the positives were cut from
        rp = out_dir / "refs" / f"{s['id']}.flac"
        if not rp.exists() and mine(i):
            write_ref(audio(i), rp)
        if rp.exists():
            refs[i] = str(rp)

    for sp in plan_variants(songs, seed, offsets, degrades):
        if not mine(sp["si"]):
            continue
        rel = f"videos/{sp['name']}.{ext_for(sp['deg'])}"
        path = out_dir / rel
        if path.exists():
            skipped += 1
        else:
            try:
                x, codec, af, tail = build_variant(sp, audio(sp["si"]), audio(sp["other"]), seed)
            except ValueError as ex:
                log("skip variant", sp["name"], ex)
                continue
            encode(x, path, codec, af)
            tails[sp["name"]] = tail
            made += 1
        rows.append((sp, rel))
    if len(pool) > 1 and songs:
        per_b = max(1, -(-neg_pairs // len(songs)))
        for bi, b in enumerate(songs):
            if not mine(bi):
                continue
            rel = f"videos/neg__{b['id']}.mp4"
            if (out_dir / rel).exists():
                skipped += 1
            else:
                encode(audio(bi), out_dir / rel, "aac192")
                made += 1
            prng = np.random.default_rng([seed, bi, 99])
            bkey = (b["ini"].get("name"), b["ini"].get("artist"))
            cands = [p for p in pool if p["folder"] != b["folder"]
                     and (p["ini"].get("name"), p["ini"].get("artist")) != bkey]
            for j in prng.permutation(len(cands))[:per_b]:
                neg_rows.append((rel, cands[j], b))
    tail_cache.write_text(json.dumps(tails), encoding="utf-8")
    for i, s in refs.items():
        songs[i]["ref"] = s
    return rows, neg_rows, tails, made, skipped


def write_truth(out_dir, songs, rows, neg_rows, tails, seed):
    with open(Path(out_dir) / "truth.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for sp, rel in rows:
            s, o = songs[sp["si"]], songs[sp["other"]]
            flag = {"edit": "edit_suspected", "drift": "drift_suspected"}.get(sp["deg"], "")
            w.writerow(dict(file=rel, kind=sp["kind"], offset_ms=sp["off"], degrade=sp["deg"],
                            intro=sp["intro"] if sp["off"] > 0 else "", tail_trunc_s=tails.get(sp["name"], ""),
                            ref_song=s.get("ref", s["path"]), ref_class=s.get("cls", ""), other_song=o["path"],
                            expect_match=1, expect_flag=flag, seed=seed))
        for rel, a, b in neg_rows:
            w.writerow(dict(file=rel, kind="negative", ref_song=a["path"], other_song=b["path"],
                            expect_match=0, seed=seed))
    return len(rows) + len(neg_rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--songs", type=int, default=20)
    ap.add_argument("--out", default=str(ROOT / ".cache" / "synth"))
    ap.add_argument("--scan", default=str(ROOT / ".cache" / "library_scan.json"))
    ap.add_argument("--seed", type=int, default=1234)
    ap.add_argument("--max-dur", type=float, default=120.0, help="seconds of each song used (keeps files small)")
    ap.add_argument("--neg-pairs", type=int, default=200)
    ap.add_argument("--shard", help="k/n: build only songs with index %% n == k (run n in parallel, "
                    "then once without --shard to write truth.csv)")
    ap.add_argument("--selection", help="copy this selection.json (same songs as an earlier corpus)")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    if a.selection and not (out / "selection.json").exists():
        (out / "selection.json").write_text(Path(a.selection).read_text(encoding="utf-8"), encoding="utf-8")
    pool = load_pool(a.scan)
    log(f"pool={len(pool)} songs with audio+ogg/mp3")
    songs = select_songs(pool, a.songs, a.seed, out)
    log("selected: " + ", ".join(f"{s['id']}({s['cls']})" for s in songs))
    shard = tuple(int(x) for x in a.shard.split("/")) if a.shard else None
    rows, neg, tails, made, skipped = build_corpus(songs, pool, out, a.seed, a.max_dur, a.neg_pairs, shard=shard)
    if shard:
        log(f"shard {a.shard}: made={made} skipped_existing={skipped} (truth.csv not written)")
        return
    n = write_truth(out, songs, rows, neg, tails, a.seed)
    log(f"made={made} skipped_existing={skipped} truth_rows={n} -> {out / 'truth.csv'}")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    main()
