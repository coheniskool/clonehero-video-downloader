"""Tests for offset_envelope (method B, SPEC-video-sync A7): 1 kHz envelope cross-correlation."""
import shutil
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import offset_envelope as oe

SR = oe.SR_B
TOL_MS = 5.0


def make_music(seed, dur=100.0, sr=SR):
    rng = np.random.default_rng(seed)
    y = np.zeros(int(dur * sr), np.float32)
    t = rng.uniform(0.1, 0.4)
    while t < dur - 1:
        n = int(rng.uniform(0.05, 0.25) * sr)
        a = int(t * sr)
        env = np.exp(-np.linspace(0, rng.uniform(4, 9), n))
        if rng.random() < 0.5:
            seg = rng.standard_normal(n) * env * rng.uniform(0.3, 1.0)
        else:
            f = rng.choice([110, 165, 220, 330, 440, 660]) * rng.uniform(0.98, 1.02)
            seg = np.sin(2 * np.pi * f * np.arange(n) / sr) * env * rng.uniform(0.3, 0.8)
        end = min(len(y), a + n)
        y[a:end] += seg[:end - a].astype(np.float32)
        t += rng.choice([0.125, 0.25, 0.25, 0.375, 0.5, 0.75]) * rng.uniform(0.9, 1.1)
    return y / (np.abs(y).max() + 1e-9) * 0.5


def make_video(song, lag_ms, intro_seed=99, sr=SR):
    n = int(round(abs(lag_ms) * sr / 1000))
    if lag_ms >= 0:
        return np.concatenate([make_music(intro_seed, n / sr + 0.01, sr)[:n], song])
    return song[n:]


@pytest.fixture(scope="module")
def song():
    return make_music(1)


@pytest.mark.parametrize("lag_ms", [0, 13, 250, 4321, -37, -1234, -5000])
def test_known_lag_both_directions(song, lag_ms):
    r = oe.estimate_offset_envelope(song, make_video(song, lag_ms))
    assert r['status'] == 'ok'
    assert abs(r['offset_ms'] - lag_ms) <= TOL_MS
    assert r['z'] > 5
    print(f"B lag {lag_ms}: err {r['offset_ms'] - lag_ms:+.2f} ms z {r['z']:.1f}")


def test_long_intro(song):
    r = oe.estimate_offset_envelope(song, make_video(song, 95000))
    assert abs(r['offset_ms'] - 95000) <= TOL_MS


def test_noise_added(song):
    rng = np.random.default_rng(5)
    v = make_video(song, 1500)
    v = v + rng.standard_normal(len(v)).astype(np.float32) * (v.std() * 0.5)
    r = oe.estimate_offset_envelope(song, v)
    assert abs(r['offset_ms'] - 1500) <= 10


def test_mismatched_song_low_z(song):
    good = oe.estimate_offset_envelope(song, make_video(song, 800))
    bad = oe.estimate_offset_envelope(song, make_music(2))
    assert bad['z'] < 0.5 * good['z']


def test_silent_video(song):
    r = oe.estimate_offset_envelope(song, np.zeros(SR * 60, np.float32))
    assert r['status'] == 'silent_video' and r['offset_ms'] is None


def test_agrees_with_method_a(song):
    import offset_v2 as o2
    s16 = make_music(1, 100, 16000)
    a = o2.estimate_offset(s16, make_video(s16, -2222, sr=16000))
    b = oe.estimate_offset_envelope(song, make_video(song, -2222))
    assert abs(a['offset_ms'] - b['offset_ms']) <= 30


def _write_wav(path, y, sr):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype('<i2').tobytes())


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason="ffmpeg missing")
def test_file_api(tmp_path, song):
    s = song[: SR * 60]
    _write_wav(tmp_path / 'song.wav', s, SR)
    _write_wav(tmp_path / 'vid.wav', make_video(s, -1500), SR)
    before = sorted(p.name for p in tmp_path.iterdir())
    r = oe.compute_offset_envelope(tmp_path / 'song.wav', tmp_path / 'vid.wav')
    assert abs(r['offset_ms'] + 1500) <= TOL_MS
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert oe.compute_offset_envelope(None, tmp_path / 'vid.wav')['status'] == 'no_reference_audio'
