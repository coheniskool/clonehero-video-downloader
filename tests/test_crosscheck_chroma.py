"""Tests for tools/crosscheck_chroma.py: sign convention and accuracy on ffmpeg-delayed pairs."""
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import crosscheck_chroma as cc

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
SR = 22050


def make_tonal(seed=3, dur=120.0):
    """Random chord/melody sequence: distinctive chroma over time (no repeats)."""
    rng = np.random.default_rng(seed)
    y = np.zeros(int(dur * SR), np.float32)
    t = 0.0
    while t < dur - 1:
        d = rng.uniform(0.25, 0.8)
        n = int(d * SR)
        a = int(t * SR)
        tt = np.arange(n) / SR
        seg = np.zeros(n)
        for _ in range(rng.integers(1, 4)):
            f = 110 * 2 ** (rng.integers(0, 36) / 12)
            seg += np.sin(2 * np.pi * f * tt) + 0.4 * np.sin(2 * np.pi * 2 * f * tt)
        y[a:a + n] += (seg * np.exp(-2.5 * tt) * 0.2).astype(np.float32)[:len(y) - a]
        t += d
    return y


def write_wav(path, y):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype("<i2").tobytes())


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


@pytest.fixture(scope="module")
def song(tmp_path_factory):
    d = tmp_path_factory.mktemp("cc")
    p = d / "ref.wav"
    write_wav(p, make_tonal())
    return p


def test_positive_intro(song, tmp_path):
    v = tmp_path / "video.wav"
    ffmpeg("-i", song, "-af", "adelay=3000:all=1", v)      # video has a 3 s intro
    r = cc.compute_chroma_offset(song, v)
    assert r["status"] == "ok"
    assert abs(r["offset_ms"] - 3000) <= 40


def test_negative_missing_start(song, tmp_path):
    v = tmp_path / "video.wav"
    ffmpeg("-i", song, "-af", "atrim=start=2.0,asetpts=PTS-STARTPTS", v)   # video lacks the first 2 s
    r = cc.compute_chroma_offset(song, v)
    assert r["status"] == "ok"
    assert abs(r["offset_ms"] - (-2000)) <= 40
