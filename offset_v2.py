"""Offset algorithm v2 (SPEC-video-sync.md section A1-A6, A8).

Sign convention: lag L is defined so that song time t is heard at video time t + L.
video_start_time = round(L * 1000) ms. Positive = video has an intro (skip into it);
negative = video is missing the start of the song (delay the video).

Pure entry point (no ffmpeg): ``estimate_offset(song, video, sr)``.
File entry point: ``compute_offset_v2(song_path, video_path)``.
Nothing is ever written next to the song; audio is piped from ffmpeg.
"""
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

# ---------------------------------------------------------------- constants
# All tunables live here (T8 recalibrates the [cal] ones from measured data).
ALGO_VERSION = "v2.0"
SR = 16000                       # A1 decode rate
HOP = 64                         # A2 -> 4 ms frames at 16 kHz
FRAME_S = HOP / SR
N_FFT = 1024
N_MELS = 64
ONSET_MAX_SIZE = 3
NORM_MA_S = 0.5                  # A2 moving-average subtraction
NORM_CLIP = 6.0
WINDOW_S = 20.0                  # A3
WINDOW_SPAN = (0.08, 0.92)
WINDOWS_PER_S = 25.0             # N = clamp(round(song_dur / 25), 6, 10)
N_MIN, N_MAX = 6, 10
VALID_RMS_DBFS = -45.0
VALID_STD_REL = 0.2
MIN_VALID_WINDOWS = 4
LAG_MIN_S = -30.0                # A4 bounded range
LAG_PAD_S = 30.0
PEAK_EXCL_S = 0.25               # second-peak exclusion
WIDE_CONF = 0.40                 # [cal] fallback trigger
WIDE_LAG_MIN_FRAC = 0.3
CLUSTER_TOL_S = 0.025            # A5
MAJORITY_FRAC = 0.6
MAJORITY_MIN = 4
EDIT_DIFF_S = 0.25
DRIFT_SLOPE_MS_PER_S = 0.25
DRIFT_NEAR_S = 0.5
STRONG_RHO = 0.25                # window counts as "strong" for edit/drift checks
G_RHO0, G_RHO_RANGE = 0.10, 0.30  # A6 [cal]
H_MARGIN_RANGE = 0.15
CONF_ACCEPT = 0.70               # [cal]
CONF_REVIEW = 0.40               # [cal]
SPREAD_OK_MS = 10.0
SILENT_RMS_DBFS = -70.0          # video decoded audio quieter than this = silent
SANITY_LAG_MIN_MS = -30000.0
SANITY_VIDEO_TAIL_MS = 20000.0
SANITY_SLACK_MS = 30000.0

AUDIO_EXTS = ('.ogg', '.opus', '.mp3', '.wav')


# ---------------------------------------------------------------- features
def _moving_average(x, n):
    n = max(1, int(n))
    if n == 1 or len(x) == 0:
        return x.copy()
    c = np.cumsum(np.insert(x, 0, 0.0))
    half = n // 2
    idx = np.arange(len(x))
    lo = np.clip(idx - half, 0, len(x))
    hi = np.clip(idx + half + 1, 0, len(x))
    return (c[hi] - c[lo]) / (hi - lo)


def onset_envelope(y, sr=SR):
    """A2: SuperFlux-style median-aggregated onset strength at 4 ms frames,
    centred moving average removed and global-std normalised (NOT yet clipped)."""
    import librosa
    y = np.asarray(y, dtype=np.float32)
    env = librosa.onset.onset_strength(
        y=y, sr=sr, n_fft=N_FFT, hop_length=int(round(sr * FRAME_S)), n_mels=N_MELS,
        lag=1, max_size=ONSET_MAX_SIZE, aggregate=np.median).astype(np.float64)
    env = env - _moving_average(env, round(NORM_MA_S / FRAME_S))
    sd = env.std()
    if sd > 1e-12:
        env = env / sd
    return env


def _rms_dbfs(x):
    if len(x) == 0:
        return -200.0
    r = math.sqrt(float(np.mean(np.square(x, dtype=np.float64))))
    return 20 * math.log10(max(r, 1e-12))


# ---------------------------------------------------------------- NCC search
def _ncc_peak(v, w, t0, lag_min_f, lag_max_f):
    """Pearson NCC of template w (starting at song frame t0) against video envelope v over
    lag range [lag_min_f, lag_max_f] frames. Returns (lag_frames_float, rho, rho2) or None."""
    W = len(w)
    s_lo = max(0, t0 + lag_min_f)
    s_hi = min(len(v) - W, t0 + lag_max_f)
    if s_hi < s_lo:
        return None
    wz = w - w.mean()
    wn = math.sqrt(float(np.dot(wz, wz)))
    if wn < 1e-9:
        return None
    seg = v[s_lo:s_hi + W]
    num = fftconvolve(seg, wz[::-1], mode='valid')          # len = s_hi - s_lo + 1
    c1 = np.concatenate(([0.0], np.cumsum(seg)))
    c2 = np.concatenate(([0.0], np.cumsum(seg * seg)))
    n = len(num)
    sums = c1[W:W + n] - c1[:n]
    sums2 = c2[W:W + n] - c2[:n]
    var = np.maximum(sums2 - sums * sums / W, 1e-12)
    ncc = num / (np.sqrt(var) * wn)
    k = int(np.argmax(ncc))
    rho = float(ncc[k])
    if 0 < k < n - 1:
        a, b, c = ncc[k - 1], ncc[k], ncc[k + 1]
        d = a - 2 * b + c
        delta = 0.5 * (a - c) / d if abs(d) > 1e-12 else 0.0
        delta = float(np.clip(delta, -1, 1))
    else:
        delta = 0.0
    excl = int(round(PEAK_EXCL_S / FRAME_S))
    mask = np.ones(n, bool)
    mask[max(0, k - excl):k + excl + 1] = False
    rho2 = float(ncc[mask].max()) if mask.any() else 0.0
    return (s_lo + k + delta - t0), rho, rho2


# ---------------------------------------------------------------- consensus
def _weighted_median(vals, wts):
    vals = np.asarray(vals, float)
    wts = np.maximum(np.asarray(wts, float), 1e-9)
    o = np.argsort(vals)
    vals, wts = vals[o], wts[o]
    cw = np.cumsum(wts)
    return float(vals[np.searchsorted(cw, 0.5 * cw[-1])])


def _cluster(lags_s, tol=CLUSTER_TOL_S):
    """Single linkage on sorted lags. Returns list of index lists."""
    order = np.argsort(lags_s)
    groups, cur = [], [order[0]]
    for a, b in zip(order[:-1], order[1:]):
        if lags_s[b] - lags_s[a] <= tol:
            cur.append(b)
        else:
            groups.append(cur)
            cur = [b]
    groups.append(cur)
    return groups


def _search(song_env, video_env, wins, lag_lo_s, lag_hi_s):
    lo = int(math.floor(lag_lo_s / FRAME_S))
    hi = int(math.ceil(lag_hi_s / FRAME_S))
    Wf = int(round(WINDOW_S / FRAME_S))
    out = []
    for w in wins:
        t0 = w['t0']
        wl = min(Wf, len(song_env) - t0)
        r = _ncc_peak(video_env, _clip(song_env[t0:t0 + wl]), t0, lo, hi) if w['valid'] else None
        if r is None:
            out.append(dict(w, lag_s=None, rho=0.0, margin=0.0))
        else:
            lag_f, rho, rho2 = r
            out.append(dict(w, lag_s=lag_f * FRAME_S, rho=rho, margin=rho - rho2))
    return out


def _clip(x):
    return np.clip(x, -NORM_CLIP, NORM_CLIP)


def _consensus(results):
    """A5/A6 on search results (valid windows only). Returns dict."""
    good = [r for r in results if r['valid'] and r['lag_s'] is not None]
    n_valid = sum(1 for r in results if r['valid'])
    if not good:
        return dict(conf=0.0, n_valid=n_valid, n_cluster=0, offset_s=None, spread_ms=None,
                    flags=[], edit=False, drift=False, cluster_idx=[])
    lags = np.array([r['lag_s'] for r in good])
    rhos = np.array([r['rho'] for r in good])
    margins = np.array([r['margin'] for r in good])
    groups = _cluster(lags)
    best = max(groups, key=lambda g: (len(g), float(rhos[g].sum())))
    offset_s = _weighted_median(lags[best], rhos[best])
    spread_ms = float(np.median(np.abs(lags[best] - np.median(lags[best]))) * 1000)
    f = len(best) / max(n_valid, 1)
    g = float(np.clip((np.median(rhos[best]) - G_RHO0) / G_RHO_RANGE, 0, 1))
    h = float(np.clip(np.median(margins[best]) / H_MARGIN_RANGE, 0, 1))
    conf = float(f * math.sqrt(g * h))

    # edit flag: second cluster with >=2 strong windows >250 ms away, or a strong step change
    strong = rhos >= STRONG_RHO
    edit = False
    for g2 in groups:
        if g2 is best:
            continue
        gs = [i for i in g2 if strong[i]]
        if len(gs) >= 2 and abs(np.median(lags[gs]) - offset_s) > EDIT_DIFF_S:
            edit = True
    t_order = np.argsort([good[i]['t0'] for i in range(len(good))])
    prev = None
    for i in t_order:
        if not strong[i]:
            continue
        if prev is not None and abs(lags[i] - lags[prev]) > EDIT_DIFF_S:
            edit = True
        prev = i
    prop_s = offset_s
    if edit:   # proposal = cluster containing the earliest strong valid window
        first = next((i for i in t_order if strong[i]), t_order[0])
        grp = next(g2 for g2 in groups if first in g2)
        prop_s = _weighted_median(lags[grp], rhos[grp])

    # drift: slope of lag vs window time over strong windows near the main lag
    near = [i for i in range(len(good)) if strong[i] and abs(lags[i] - offset_s) <= DRIFT_NEAR_S]
    drift = False
    slope = None
    if len(near) >= 4:
        tt = np.array([good[i]['t0'] * FRAME_S for i in near])
        if tt.max() - tt.min() > 20:
            slope = float(np.polyfit(tt, lags[near] * 1000.0, 1)[0])
            drift = abs(slope) > DRIFT_SLOPE_MS_PER_S
    return dict(conf=conf, n_valid=n_valid, n_cluster=len(best), offset_s=prop_s,
                main_offset_s=offset_s, spread_ms=spread_ms, edit=edit, drift=drift,
                slope_ms_per_s=slope, cluster_idx=best,
                rho_med=float(np.median(rhos[best])), margin_med=float(np.median(margins[best])))


# ---------------------------------------------------------------- pure entry
def estimate_offset(song, video, sr=SR, song_dur=None, video_dur=None):
    """Pure in-memory estimate. ``song``/``video`` are mono float arrays at ``sr``.
    Returns the result dict (see compute_offset_v2)."""
    song = np.asarray(song, dtype=np.float32)
    video = np.asarray(video, dtype=np.float32)
    song_dur = song_dur if song_dur else len(song) / sr
    video_dur = video_dur if video_dur else len(video) / sr
    base = dict(offset_ms=None, offset_ms_int=None, confidence=0.0, spread_ms=None, flags=[],
                status='error', windows=[], n_windows=0, n_valid=0, n_cluster=0,
                song_dur=song_dur, video_dur=video_dur, algo_version=ALGO_VERSION)
    if len(video) == 0 or _rms_dbfs(video) < SILENT_RMS_DBFS:
        return dict(base, status='silent_video', flags=['silent_video'])
    if len(song) < sr * 2 or len(video) < sr * 2:
        return dict(base, status='error', flags=['too_short'])

    song_env = onset_envelope(song, sr)
    video_env = _clip(onset_envelope(video, sr))
    song_env_pre = song_env
    # per-window validity
    n = int(np.clip(round(song_dur / WINDOWS_PER_S), N_MIN, N_MAX))
    win_s = min(WINDOW_S, song_dur * 0.5)
    Wf = int(round(win_s / FRAME_S))
    centres = np.linspace(WINDOW_SPAN[0], WINDOW_SPAN[1], n) * song_dur
    wins = []
    for c in centres:
        t0 = int(round((c - win_s / 2) / FRAME_S))
        t0 = int(np.clip(t0, 0, max(0, len(song_env) - Wf)))
        a, b = int(t0 * HOP), int((t0 + Wf) * HOP)
        wins.append(dict(t0=t0, t_s=t0 * FRAME_S, rms_db=_rms_dbfs(song[a:b]),
                         env_std=float(song_env_pre[t0:t0 + Wf].std())))
    med_std = float(np.median([w['env_std'] for w in wins])) or 1e-9
    for w in wins:
        w['valid'] = bool(w['rms_db'] > VALID_RMS_DBFS and w['env_std'] > VALID_STD_REL * med_std)

    def run(lo_s, hi_s):
        res = _search(song_env, video_env, wins, lo_s, hi_s)
        return res, _consensus(res)

    hi = max(-LAG_MIN_S, video_dur - song_dur + LAG_PAD_S)
    results, cons = run(LAG_MIN_S, hi)
    flags = []
    wide = False
    if cons['conf'] < WIDE_CONF:
        r2, c2 = run(-WIDE_LAG_MIN_FRAC * song_dur, video_dur - WINDOW_S)
        wide = True
        flags.append('wide_search')
        if c2['conf'] > cons['conf']:
            results, cons = r2, c2

    out = dict(base)
    out['windows'] = [dict(t_s=r['t_s'], valid=r['valid'], lag_ms=None if r['lag_s'] is None else r['lag_s'] * 1000,
                           rho=r['rho'], margin=r['margin'], rms_db=r['rms_db']) for r in results]
    out['n_windows'] = len(wins)
    out['n_valid'] = cons['n_valid']
    out['n_cluster'] = cons['n_cluster']
    out['confidence'] = cons['conf']
    out['spread_ms'] = cons['spread_ms']
    if cons['offset_s'] is None:
        out.update(status='reject', flags=flags + ['no_valid_windows'])
        return out
    off_ms = cons['offset_s'] * 1000
    out['offset_ms'] = float(off_ms)
    out['offset_ms_int'] = int(round(off_ms))
    if cons.get('slope_ms_per_s') is not None:
        out['drift_slope_ms_per_s'] = cons['slope_ms_per_s']

    nv = cons['n_valid']
    majority = cons['n_cluster'] >= max(MAJORITY_MIN, math.ceil(MAJORITY_FRAC * nv))
    if cons['edit']:
        flags.append('edit_suspected')
    if cons['drift']:
        flags.append('drift_suspected')
    if nv < MIN_VALID_WINDOWS:
        flags.append('low_information')
    if not majority:
        flags.append('no_majority')
    # A8 sanity
    if (off_ms < SANITY_LAG_MIN_MS or off_ms > (video_dur * 1000 - SANITY_VIDEO_TAIL_MS)
            or off_ms > (video_dur - song_dur) * 1000 + SANITY_SLACK_MS):
        flags.append('implausible_magnitude')

    conf = cons['conf']
    if conf < CONF_REVIEW:
        status = 'reject'
    elif (conf >= CONF_ACCEPT and majority and cons['spread_ms'] <= SPREAD_OK_MS
          and not (set(flags) - {'wide_search'}) and not wide):
        status = 'ok'
    else:
        status = 'review'
    out['status'] = status
    out['flags'] = flags
    return out


# ---------------------------------------------------------------- ffmpeg I/O
def _tool(name):
    return shutil.which(name) or name


def has_audio_stream(path):
    r = subprocess.run([_tool('ffprobe'), '-v', 'error', '-select_streams', 'a',
                        '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', str(path)],
                       capture_output=True, text=True)
    return r.returncode == 0 and 'audio' in r.stdout


def probe_duration(path):
    r = subprocess.run([_tool('ffprobe'), '-v', 'error', '-show_entries', 'format=duration',
                        '-of', 'csv=p=0', str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def decode_pcm(path, sr=SR):
    """Decode to mono float32 at ``sr`` through a pipe (no temp files)."""
    r = subprocess.run([_tool('ffmpeg'), '-v', 'error', '-nostdin', '-i', str(path), '-vn',
                        '-ac', '1', '-ar', str(sr), '-f', 'f32le', '-'], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(f"ffmpeg decode failed for {path}: {r.stderr[-200:]!r}")
    return np.frombuffer(r.stdout, dtype='<f4').astype(np.float32)


def find_song_audio(song_dir):
    song_dir = Path(song_dir)
    for ext in AUDIO_EXTS:
        m = sorted(song_dir.glob('song*' + ext))
        if m:
            return m[0]
    files = [f for f in song_dir.glob('*') if f.suffix.lower() in set(AUDIO_EXTS)]
    return files[0] if len(files) == 1 else None


def compute_offset_v2(song_path, video_path):
    """File-level API. Returns dict: offset_ms (float, sub-ms), offset_ms_int, confidence 0..1,
    spread_ms, flags, status in {ok, review, reject, silent_video, no_reference_audio, error},
    windows (per-window details)."""
    err = dict(offset_ms=None, offset_ms_int=None, confidence=0.0, spread_ms=None, flags=[],
               windows=[], algo_version=ALGO_VERSION)
    try:
        if song_path is None or not Path(song_path).exists():
            return dict(err, status='no_reference_audio', flags=['no_reference_audio'])
        if not has_audio_stream(video_path):
            return dict(err, status='silent_video', flags=['silent_video'])
        sd, vd = probe_duration(song_path), probe_duration(video_path)
        song, video = decode_pcm(song_path), decode_pcm(video_path)
        return estimate_offset(song, video, SR, song_dur=sd or None, video_dur=vd or None)
    except Exception as e:  # decode failure etc. -> retried next run
        return dict(err, status='error', flags=['error'], error=str(e))


if __name__ == '__main__':
    import sys
    print(json.dumps({k: v for k, v in compute_offset_v2(sys.argv[1], sys.argv[2]).items()
                      if k != 'windows'}, indent=1))
