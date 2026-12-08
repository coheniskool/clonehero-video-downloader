import shutil
import subprocess
from pathlib import Path

import pytest

import run_cache
import video_screen as vs

ROOT = Path(r"M:\_Organized\Test")
A = ROOT / "Coldplay - Clocks" / "song.ogg"
B = ROOT / "My Chemical Romance - Helena" / "song.ogg"

pytestmark = pytest.mark.skipif(
    not (A.exists() and B.exists() and shutil.which("fpcalc") and shutil.which("ffmpeg")),
    reason=r"needs fpcalc, ffmpeg and M:\_Organized\Test audio",
)


def _ff(src, dst, *args, pre=()):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *pre, "-i", str(src), "-t", "300", *args, str(dst)],
                   check=True, capture_output=True)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    d = tmp_path_factory.mktemp("fp")
    orig = d / "a.wav"
    _ff(A, orig, "-ac", "2", "-ar", "44100", pre=())
    # re-encoded lossy + noise
    noisy = d / "noisy.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(orig), "-f", "lavfi", "-i",
                    "anoisesrc=a=0.02:c=pink:r=44100", "-filter_complex",
                    "[0][1]amix=inputs=2:duration=first:normalize=0", "-b:a", "96k", str(noisy)],
                   check=True, capture_output=True)
    # 6 s intro of silence (delay)
    delayed = d / "delayed.m4a"
    _ff(orig, delayed, "-af", "adelay=6000|6000", "-b:a", "128k")
    other = d / "b.wav"
    _ff(B, other, "-ac", "2", "-ar", "44100", pre=())
    return dict(orig=orig, noisy=noisy, delayed=delayed, other=other)


def test_same_song_reencoded_noised_matches(files):
    r = vs.compare_audio_fingerprint(files["orig"], files["noisy"])
    print("noisy", r)
    assert r["verdict"] == "match"


def test_same_song_delayed_matches_with_lag(files):
    r = vs.compare_audio_fingerprint(files["orig"], files["delayed"])
    print("delayed", r)
    assert r["verdict"] == "match"
    assert abs(r["lag_s"] - 6.0) < 0.3


def test_different_songs(files):
    r = vs.compare_audio_fingerprint(files["orig"], files["other"])
    print("different", r)
    assert r["verdict"] == "different"
    assert r["sim"] < 0.58
    # also with a relaxed overlap so a real similarity value is measured
    sfp = vs.fingerprint_file(files["orig"], None, 300)
    ofp = vs.fingerprint_file(files["other"], None, 300)
    sim, _ = vs.fingerprint_similarity(sfp, ofp, min_overlap=60)
    print("different relaxed", sim)
    assert sim < 0.58


def test_verdict_thresholds():
    assert vs.fingerprint_verdict(0.65) == "match"
    assert vs.fingerprint_verdict(0.60) == "uncertain"
    assert vs.fingerprint_verdict(0.5799) == "different"


def test_no_overlap_is_different():
    sim, k = vs.fingerprint_similarity([1] * 10, [1] * 10, min_overlap=500)
    assert k is None and vs.fingerprint_verdict(sim) == "different"


def test_cache_hit(files, tmp_path, monkeypatch):
    cache = run_cache.CacheDirs(tmp_path / "c")
    calls = []
    real = vs._run_fpcalc
    monkeypatch.setattr(vs, "_run_fpcalc", lambda *a, **k: calls.append(1) or real(*a, **k))
    f1 = vs.fingerprint_file(files["orig"], cache, 60)
    f2 = vs.fingerprint_file(files["orig"], cache, 60)
    assert f1 == f2 and len(calls) == 1


def test_silence_does_not_match():
    sim, k = vs.fingerprint_similarity([7] * 600, [7] * 600)
    assert k is None and vs.fingerprint_verdict(sim) == "different"
