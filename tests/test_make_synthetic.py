import csv, importlib.util, shutil, subprocess
from pathlib import Path
import numpy as np
import pytest

spec = importlib.util.spec_from_file_location("make_synthetic", Path(__file__).resolve().parents[1] / "tools" / "make_synthetic.py")
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")


def _tone(path, hz, dur=2):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={dur}", str(path)], check=True)


def _dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def test_corpus_truth_offsets_and_resume(tmp_path):
    pool, songs = [], []
    for i, hz in enumerate((440, 660, 880)):
        p = tmp_path / f"t{i}.wav"
        _tone(p, hz)
        e = dict(folder=str(tmp_path / f"f{i}"), path=str(p), dur=2.0, ini={"name": f"n{i}", "artist": "a"})
        pool.append(e)
        songs.append({**e, "id": f"s{i:02d}_x", "cls": ms.CLASSES[i]})
    out = tmp_path / "synth"
    offs = [-500, 0, 250, 1500]
    args = (songs, pool, out, 7, 2, 3, offs, ["aac96", "noise10"])
    rows, neg, tails, made, skipped = ms.build_corpus(*args)
    assert made > 0 and skipped == 0
    n = ms.write_truth(out, songs, rows, neg, tails, 7)
    t = list(csv.DictReader(open(out / "truth.csv", encoding="utf-8")))
    assert len(t) == n
    assert {"clean", "codec", "noise", "edit", "drift", "negative"} <= {r["kind"] for r in t}
    clean = {int(r["offset_ms"]): r for r in t if r["kind"] == "clean" and r["file"].startswith("videos/s00")}
    # +1500 ms intro => video longer than song by 1.5 s (minus tail truncation); -500 => shorter by 0.5 s
    for off in (1500, -500):
        r = clean[off]
        want = 2 + off / 1000 - float(r["tail_trunc_s"])
        assert abs(_dur(out / r["file"]) - want) < 0.15, (off, r["file"])
    assert all(r["expect_match"] == "0" for r in t if r["kind"] == "negative")
    assert all(r["ref_song"] != r["other_song"] for r in t if r["kind"] == "negative")
    # deterministic + resumable: second run makes nothing and gives an identical truth.csv
    first = (out / "truth.csv").read_text(encoding="utf-8")
    rows2, neg2, tails2, made2, skipped2 = ms.build_corpus(*args)
    ms.write_truth(out, songs, rows2, neg2, tails2, 7)
    assert made2 == 0 and skipped2 > 0
    assert (out / "truth.csv").read_text(encoding="utf-8") == first


def test_pink_noise_and_offset_sign():
    rng = np.random.default_rng(0)
    nz = ms.pink_noise(ms.SR, rng)
    assert abs(ms.rms(nz) - 1.0) < 0.05
    x = np.ones((2 * ms.SR, 2), np.float32)
    assert len(ms.apply_offset(x, 250, "silence", x, rng)) == 2 * ms.SR + int(0.25 * ms.SR)
    assert len(ms.apply_offset(x, -250, "silence", x, rng)) == 2 * ms.SR - int(0.25 * ms.SR)
