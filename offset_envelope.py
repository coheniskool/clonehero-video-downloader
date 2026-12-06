"""Method B cross-check (SPEC-video-sync.md A7): independent feature and algorithm.

1 kHz amplitude-envelope global cross-correlation (no windows). Same sign convention as
offset_v2: lag L > 0 means song time t is heard at video time t + L (video has an intro).
"""
import math
import subprocess

import numpy as np
from scipy.signal import butter, correlate, sosfiltfilt

import offset_v2 as _v2

ALGO_VERSION = "envB2"   # T8: reference = stem mix (envB1 used song.ogg only)
SR_B = 8000
ENV_SR = 1000
LP_HZ = 20.0
LOG_GAIN = 100.0
MA_S = 0.2
LAG_MIN_S = -30.0
LAG_PAD_S = 30.0
SILENT_RMS_DBFS = -70.0


def envelope_1k(y, sr=SR_B):
    """abs -> 4th-order Butterworth LP 20 Hz (zero phase) -> decimate to 1 kHz ->
    log1p(100x) -> minus 200 ms moving average."""
    y = np.abs(np.asarray(y, dtype=np.float64))
    sos = butter(4, LP_HZ, btype='low', fs=sr, output='sos')
    e = sosfiltfilt(sos, y)
    step = int(round(sr / ENV_SR))
    e = np.maximum(e[::step], 0.0)
    e = np.log1p(LOG_GAIN * e)
    return e - _v2._moving_average(e, round(MA_S * ENV_SR))


def estimate_offset_envelope(song, video, sr=SR_B, song_dur=None, video_dur=None):
    """Pure in-memory method B. Returns dict(offset_ms, z, status, flags)."""
    song = np.asarray(song, dtype=np.float32)
    video = np.asarray(video, dtype=np.float32)
    song_dur = song_dur or len(song) / sr
    video_dur = video_dur or len(video) / sr
    base = dict(offset_ms=None, z=0.0, status='error', flags=[], algo='envelope_1k')
    if len(video) == 0 or _v2._rms_dbfs(video) < SILENT_RMS_DBFS:
        return dict(base, status='silent_video', flags=['silent_video'])
    if len(song) < sr * 2 or len(video) < sr * 2:
        return dict(base, flags=['too_short'])
    return estimate_from_envelopes(envelope_1k(song, sr), envelope_1k(video, sr), song_dur, video_dur)


def estimate_from_envelopes(s, v, song_dur, video_dur):
    """Core of method B on two 1 kHz envelopes (T8: split out so evaluation can cache envelopes)."""
    base = dict(offset_ms=None, z=0.0, status='error', flags=[], algo='envelope_1k')
    s = (s - s.mean()) / (s.std() + 1e-12)
    v = (v - v.mean()) / (v.std() + 1e-12)
    c = correlate(v, s, mode='full', method='fft')   # index k <-> lag = k - (len(s)-1) samples
    lags = np.arange(len(c)) - (len(s) - 1)
    lo = int(LAG_MIN_S * ENV_SR)
    hi = int(max(-LAG_MIN_S, video_dur - song_dur + LAG_PAD_S) * ENV_SR)
    m = (lags >= lo) & (lags <= hi)
    if not m.any():
        return dict(base, flags=['empty_range'])
    idx = np.flatnonzero(m)
    seg = c[idx]
    k = int(np.argmax(seg))
    delta = 0.0
    if 0 < k < len(seg) - 1:
        a, b, cc = seg[k - 1], seg[k], seg[k + 1]
        d = a - 2 * b + cc
        if abs(d) > 1e-12:
            delta = float(np.clip(0.5 * (a - cc) / d, -1, 1))
    z = float((seg[k] - seg.mean()) / (seg.std() + 1e-12))
    off_ms = (lags[idx[k]] + delta) * 1000.0 / ENV_SR
    return dict(base, offset_ms=float(off_ms), z=z, status='ok')


def compute_offset_envelope(song_path, video_path):
    """File-level API: ffmpeg mono 8 kHz pipe for both inputs. Never writes temp files."""
    base = dict(offset_ms=None, z=0.0, status='error', flags=[], algo='envelope_1k')
    try:
        if song_path is None:
            return dict(base, status='no_reference_audio', flags=['no_reference_audio'])
        if not _v2.has_audio_stream(video_path):
            return dict(base, status='silent_video', flags=['silent_video'])
        vd = _v2.probe_duration(video_path)
        song, sd = _v2.decode_reference(song_path, SR_B)   # all stems summed (T8)
        video = _v2.decode_pcm(video_path, SR_B)
        return estimate_offset_envelope(song, video, SR_B, sd or None, vd or None)
    except Exception as e:
        return dict(base, flags=['error'], error=str(e))
