"""Tests for offset_v2 (SPEC-video-sync A1-A6, A8). Synthetic music-like signals, known lags."""
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import offset_v2 as o2

SR = 16000
TOL_MS = 5.0


def make_music(seed, dur=100.0, sr=SR):
    """Irregular drum-like bursts + decaying tonal notes: has distinctive onset structure."""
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
    """lag>0: prepend an intro of other music; lag<0: drop start of the song."""
    n = int(round(abs(lag_ms) * sr / 1000))
    if lag_ms >= 0:
        return np.concatenate([make_music(intro_seed, n / sr + 0.01, sr)[:n], song])
    return song[n:]


@pytest.fixture(scope="module")
def song():
    return make_music(1)


@pytest.mark.parametrize("lag_ms", [0, 13, 250, 4321, -37, -1234, -5000])
def test_known_lag_both_directions(song, lag_ms):
    r = o2.estimate_offset(song, make_video(song, lag_ms))
    assert r['status'] == 'ok', r['flags']
    assert abs(r['offset_ms'] - lag_ms) <= TOL_MS
    assert r['confidence'] >= o2.CONF_ACCEPT
    print(f"lag {lag_ms}: err {r['offset_ms'] - lag_ms:+.2f} ms conf {r['confidence']:.2f}")


def test_sign_intro_is_positive(song):
    r = o2.estimate_offset(song, make_video(song, 4321))
    assert r['offset_ms'] > 0 and r['offset_ms_int'] == round(r['offset_ms'])


def test_long_intro_prepended(song):
    r = o2.estimate_offset(song, make_video(song, 95000))
    assert abs(r['offset_ms'] - 95000) <= TOL_MS
    assert 'implausible_magnitude' not in r['flags']
    assert r['status'] == 'ok'


def test_noise_added(song):
    rng = np.random.default_rng(5)
    v = make_video(song, 1500)
    v = v + rng.standard_normal(len(v)).astype(np.float32) * (v.std() * 0.5)   # ~6 dB SNR
    r = o2.estimate_offset(song, v)
    assert abs(r['offset_ms'] - 1500) <= 10
    assert r['status'] in ('ok', 'review')


def test_gain_change_and_bandpass(song):
    from scipy.signal import butter, sosfiltfilt
    v = make_video(song, 777) * 0.1
    v = sosfiltfilt(butter(4, [200, 4000], 'band', fs=SR, output='sos'), v).astype(np.float32)
    r = o2.estimate_offset(song, v)
    assert abs(r['offset_ms'] - 777) <= TOL_MS and r['status'] == 'ok'


def test_mismatched_song_not_ok(song):
    other = make_music(2)
    r = o2.estimate_offset(song, other)
    assert r['status'] != 'ok'
    assert r['confidence'] < o2.CONF_ACCEPT


def test_mismatched_with_intro_not_ok(song):
    r = o2.estimate_offset(song, make_video(make_music(3), 2000))
    assert r['status'] in ('reject', 'review') and r['status'] != 'ok'


def test_silent_video(song):
    r = o2.estimate_offset(song, np.zeros(SR * 60, np.float32))
    assert r['status'] == 'silent_video' and r['offset_ms'] is None


def test_edit_suspected(song):
    cut = int(50 * SR)
    v = np.concatenate([song[:cut], song[cut + 3 * SR:]])
    r = o2.estimate_offset(song, v)
    assert 'edit_suspected' in r['flags'] and r['status'] == 'review'


def test_drift_suspected(song):
    # 0.2 % time stretch via resampling
    idx = np.arange(0, len(song) - 1, 1.002)
    v = np.interp(idx, np.arange(len(song)), song).astype(np.float32)
    r = o2.estimate_offset(song, v)
    assert 'drift_suspected' in r['flags'] and r['status'] != 'ok'


def test_sanity_bound_flag():
    # magnitude bound A8: offset beyond video_dur - 20 s must be flagged
    song = make_music(7, 40)
    v = make_video(song, 0)
    r = o2.estimate_offset(song, v, video_dur=10.0)   # lie about duration
    assert 'implausible_magnitude' in r['flags'] and r['status'] != 'ok'


def test_real_song_known_delay():
    root = Path(r"M:\_Organized\Test")
    ffmpeg = shutil.which('ffmpeg')
    files = sorted(root.glob('*/song.*')) if root.exists() else []
    files = [f for f in files if f.suffix.lower() in ('.ogg', '.opus', '.mp3', '.wav')]
    if not files or not ffmpeg:
        pytest.skip("no real song available")
    y = None
    for f in files:   # first file that is audible across its first 100 s
        cand = o2.decode_pcm(f)[: SR * 100]
        if len(cand) >= SR * 90 and all(
                o2._rms_dbfs(cand[i:i + SR * 10]) > -45 for i in range(0, len(cand) - SR * 10 + 1, SR * 10)):
            y, files = cand, [f]
            break
    if y is None:
        pytest.skip("no audible real song")
    for lag in (2750, -1900):
        r = o2.estimate_offset(y, make_video(y, lag))
        assert abs(r['offset_ms'] - lag) <= TOL_MS, (files[0], lag, r['offset_ms'])
        assert r['status'] == 'ok'


def _write_wav(path, y, sr=SR):
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(y, -1, 1) * 32767).astype('<i2').tobytes())


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason="ffmpeg missing")
def test_file_api_end_to_end(tmp_path, song):
    s = song[: SR * 60]
    _write_wav(tmp_path / 'song.wav', s)
    _write_wav(tmp_path / 'vid.wav', make_video(s, 3000))
    before = sorted(p.name for p in tmp_path.iterdir())
    r = o2.compute_offset_v2(tmp_path / 'song.wav', tmp_path / 'vid.wav')
    assert abs(r['offset_ms'] - 3000) <= TOL_MS and r['status'] == 'ok'
    assert sorted(p.name for p in tmp_path.iterdir()) == before   # no temp files


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason="ffmpeg missing")
def test_file_api_silent_video_and_missing_reference(tmp_path, song):
    _write_wav(tmp_path / 'song.wav', song[: SR * 30])
    vid = tmp_path / 'silent.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=64x64:d=2',
                    '-pix_fmt', 'yuv420p', str(vid)], check=True)
    assert o2.compute_offset_v2(tmp_path / 'song.wav', vid)['status'] == 'silent_video'
    assert o2.compute_offset_v2(None, vid)['status'] == 'no_reference_audio'
    assert o2.compute_offset_v2(tmp_path / 'song.wav', tmp_path / 'nope.mp4')['status'] in ('error', 'silent_video')


def test_reference_stems_mix_all_instrument_stems(tmp_path):
    """T8: in a multitrack chart song.ogg is only the backing stem; the reference is the sum of stems."""
    for n in ('song.ogg', 'guitar.ogg', 'drums_1.ogg', 'drums_2.ogg', 'vocals.ogg', 'crowd.ogg',
              'preview.ogg', 'notes.mid'):
        (tmp_path / n).write_bytes(b'')
    names = [p.name for p in o2.reference_stems(tmp_path / 'song.ogg')]
    assert names[0] == 'song.ogg'
    assert set(names) == {'song.ogg', 'guitar.ogg', 'drums_1.ogg', 'drums_2.ogg', 'vocals.ogg'}
    solo = tmp_path / 'ref.flac'
    assert o2.reference_stems(solo) == [solo]


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason="ffmpeg missing")
def test_file_api_uses_stem_mix(tmp_path, song):
    """Backing stem silent except the first seconds, instruments carry the music: the mix must match."""
    s = song[: SR * 60]
    backing = s.copy()
    backing[SR * 5:] = 0
    inst = s.copy()
    inst[:SR * 5] = 0
    _write_wav(tmp_path / 'song.wav', backing)
    _write_wav(tmp_path / 'guitar.wav', inst)
    _write_wav(tmp_path / 'vid.wav', make_video(s, 2500))
    r = o2.compute_offset_v2(tmp_path / 'song.wav', tmp_path / 'vid.wav')
    assert abs(r['offset_ms'] - 2500) <= TOL_MS and r['status'] == 'ok'


def test_video_shorter_than_song_offset_found(song):
    """T8: a video holding only the first half of the song (truncated upload) still yields the right lag
    (windows are placed where they can land inside the video); it need not be auto-accepted."""
    v = make_video(song, 1200)[: SR * 50]
    r = o2.estimate_offset(song, v)
    assert abs(r['offset_ms'] - 1200) <= TOL_MS
