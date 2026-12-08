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
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

# ---------------------------------------------------------------- constants
# All tunables live here (T8 recalibrates the [cal] ones from measured data).
ALGO_VERSION = "v2.1"
SR = 16000                       # A1 decode rate
HOP = 64                         # A2 -> 4 ms frames at 16 kHz
FRAME_S = HOP / SR
N_FFT = 1024
N_MELS = 64
ONSET_MAX_SIZE = 3
ONSET_AGG = np.mean              # T8: was np.median -> envelope exactly 0 on most frames (sparse spikes)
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
STRONG_MARGIN = 0.05             # [cal T8] ... and its peak must dominate (rho - rho2)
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
STEM_RE = re.compile(r'^(song|guitar|rhythm|bass|keys|vocals(_\d+)?|drums(_\d+)?|harmonies)$', re.I)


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
        lag=1, max_size=ONSET_MAX_SIZE, aggregate=ONSET_AGG).astype(np.float64)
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
    out = []
    for w in wins:
        t0 = w['t0']
        wl = min(w['wf'], len(song_env) - t0)
        r = _ncc_peak(video_env, _clip(song_env[t0:t0 + wl]), t0, lo, hi) if w['valid'] else None
        if r is None:
            out.append(dict(w, lag_s=None, rho=0.0, margin=0.0))
        else:
            lag_f, rho, rho2 = r
            out.append(dict(w, lag_s=lag_f * FRAME_S, rho=rho, margin=rho - rho2))
    return out


def _clip(x):
    return np.clip(x, -NORM_CLIP, NORM_CLIP)


def _edge_windows(good, best, offset_s, video_dur):
    """T8: windows that, at the consensus lag, would lie (partly) outside the video (bool array)."""
    edge = np.zeros(len(good), bool)
    if video_dur is not None:
        tol = 2 * FRAME_S
        for i, r in enumerate(good):
            t = r['t0'] * FRAME_S + offset_s
            edge[i] = i not in best and (t < -tol or t + r['wf'] * FRAME_S > video_dur + tol)
    return edge


def _detect_edit(groups, best, lags, strong, t_order, offset_s):
    """Edit flag: a second cluster with >=2 strong windows >250 ms away, or a strong step change in time."""
    for g2 in groups:
        if g2 is best:
            continue
        gs = [i for i in g2 if strong[i]]
        if len(gs) >= 2 and abs(np.median(lags[gs]) - offset_s) > EDIT_DIFF_S:
            return True
    strong_in_time = [i for i in t_order if strong[i]]
    return any(abs(lags[i] - lags[p]) > EDIT_DIFF_S for p, i in zip(strong_in_time, strong_in_time[1:]))


def _edit_proposal(groups, lags, rhos, strong, t_order):
    """With an edit, propose the cluster containing the earliest strong valid window."""
    first = next((i for i in t_order if strong[i]), t_order[0])
    grp = next(g2 for g2 in groups if first in g2)
    return _weighted_median(lags[grp], rhos[grp])


def _detect_drift(good, lags, strong, offset_s):
    """Drift: slope of lag vs window time over strong windows near the main lag. Returns (drift, slope)."""
    near = [i for i in range(len(good)) if strong[i] and abs(lags[i] - offset_s) <= DRIFT_NEAR_S]
    if len(near) < 4:
        return False, None
    tt = np.array([good[i]['t0'] * FRAME_S for i in near])
    if tt.max() - tt.min() <= 20:
        return False, None
    slope = float(np.polyfit(tt, lags[near] * 1000.0, 1)[0])
    return abs(slope) > DRIFT_SLOPE_MS_PER_S, slope


def _consensus(results, video_dur=None):
    """A5/A6 on search results (valid windows only). Returns dict.

    T8: a window that, at the consensus lag, would lie (partly) outside the video could never have matched
    (the song extends past the video's start for a negative offset, or past its truncated end); it is an
    *edge* window, dropped from N_valid and from the edit/drift evidence instead of counting against f."""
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
    edge = _edge_windows(good, best, offset_s, video_dur)
    n_valid = n_valid - int(edge.sum())
    f = len(best) / max(n_valid, MIN_VALID_WINDOWS)   # T8: 1 window of 1 is not "all windows agree"
    g = float(np.clip((np.median(rhos[best]) - G_RHO0) / G_RHO_RANGE, 0, 1))
    h = float(np.clip(np.median(margins[best]) / H_MARGIN_RANGE, 0, 1))
    conf = float(f * math.sqrt(g * h))

    strong = (rhos >= STRONG_RHO) & (margins >= STRONG_MARGIN) & ~edge   # T8: ambiguous peaks are not evidence
    t_order = np.argsort([good[i]['t0'] for i in range(len(good))])
    edit = _detect_edit(groups, best, lags, strong, t_order, offset_s)
    prop_s = _edit_proposal(groups, lags, rhos, strong, t_order) if edit else offset_s
    drift, slope = _detect_drift(good, lags, strong, offset_s)
    return dict(conf=conf, n_valid=n_valid, n_cluster=len(best), offset_s=prop_s, n_edge=int(edge.sum()),
                main_offset_s=offset_s, spread_ms=spread_ms, edit=edit, drift=drift,
                slope_ms_per_s=slope, cluster_idx=best,
                rho_med=float(np.median(rhos[best])), margin_med=float(np.median(margins[best])))


# ---------------------------------------------------------------- pure entry
def _frame_power(y, sr=SR):
    """Mean square per analysis frame (HOP samples) -> window RMS via cumulative sums."""
    hop = int(round(sr * FRAME_S))
    n = len(y) // hop
    return np.square(y[:n * hop].astype(np.float64)).reshape(n, hop).mean(axis=1)


def features(song, video, sr=SR):
    """Everything estimate_from_features needs, computed once (T8: lets the evaluation cache features).
    Returns None-valued envelopes when an input is silent/too short (status decided by the caller)."""
    song = np.asarray(song, dtype=np.float32)
    video = np.asarray(video, dtype=np.float32)
    f = dict(song_len_s=len(song) / sr, video_len_s=len(video) / sr,
             video_rms_db=_rms_dbfs(video) if len(video) else -200.0, song_env=None, video_env=None,
             song_pow=None)
    if len(video) == 0 or f['video_rms_db'] < SILENT_RMS_DBFS or len(song) < sr * 2 or len(video) < sr * 2:
        return f
    f['song_env'] = onset_envelope(song, sr)
    f['video_env'] = onset_envelope(video, sr)
    f['song_pow'] = _frame_power(song, sr)
    return f


def estimate_offset(song, video, sr=SR, song_dur=None, video_dur=None):
    """Pure in-memory estimate. ``song``/``video`` are mono float arrays at ``sr``.
    Returns the result dict (see compute_offset_v2)."""
    return estimate_from_features(features(song, video, sr), song_dur, video_dur)


def lag_bounds(song_dur, video_dur):
    """A4 bounded (primary) lag range in seconds."""
    return LAG_MIN_S, max(-LAG_MIN_S, video_dur - song_dur + LAG_PAD_S)


def place_windows(song_env, song_pow, song_dur, video_dur, lag_lo, lag_hi):
    """A3 windows. T8: centres are spread over the part of the song that can land inside the video for
    some lag in [lag_lo, lag_hi] (the whole song for any normal video); windows that cannot be placed
    inside the video at all are marked ``searchable=False`` and excluded from N_valid."""
    n_frames = len(song_env)
    span_lo = max(0.0, -lag_hi)
    span_hi = min(song_dur, n_frames * FRAME_S, video_dur - lag_lo)
    span = max(0.0, span_hi - span_lo)
    win_s = min(WINDOW_S, max(span, 1.0) * 0.5) if span < 2 * WINDOW_S else WINDOW_S
    Wf = max(1, int(round(win_s / FRAME_S)))
    n = int(np.clip(round(span / WINDOWS_PER_S), N_MIN, N_MAX))
    centres = span_lo + np.linspace(WINDOW_SPAN[0], WINDOW_SPAN[1], n) * span
    cp = np.concatenate(([0.0], np.cumsum(song_pow)))
    wins = []
    for c in centres:
        t0 = int(round((c - win_s / 2) / FRAME_S))
        t0 = int(np.clip(t0, 0, max(0, n_frames - Wf)))
        b = min(t0 + Wf, len(song_pow))
        pw = (cp[b] - cp[t0]) / max(1, b - t0)
        t_s = t0 * FRAME_S
        searchable = (t_s + lag_lo + win_s <= video_dur + FRAME_S) and (t_s + lag_hi >= -FRAME_S)
        wins.append(dict(t0=t0, wf=Wf, t_s=t_s, rms_db=10 * math.log10(max(pw, 1e-24)),
                         env_std=float(song_env[t0:t0 + Wf].std()), searchable=bool(searchable)))
    med_std = float(np.median([w['env_std'] for w in wins])) or 1e-9
    for w in wins:
        w['valid'] = bool(w['searchable'] and w['rms_db'] > VALID_RMS_DBFS
                          and w['env_std'] > VALID_STD_REL * med_std)
    return wins


def estimate_from_features(f, song_dur=None, video_dur=None):
    song_dur = song_dur if song_dur else f['song_len_s']
    video_dur = video_dur if video_dur else f['video_len_s']
    base = dict(offset_ms=None, offset_ms_int=None, confidence=0.0, spread_ms=None, flags=[],
                status='error', windows=[], n_windows=0, n_valid=0, n_cluster=0,
                song_dur=song_dur, video_dur=video_dur, algo_version=ALGO_VERSION)
    if f['video_len_s'] == 0 or f['video_rms_db'] < SILENT_RMS_DBFS:
        return dict(base, status='silent_video', flags=['silent_video'])
    if f['song_env'] is None:
        return dict(base, status='error', flags=['too_short'])
    song_env = f['song_env']
    video_env = _clip(f['video_env'])

    def run(lo_s, hi_s):
        wins = place_windows(song_env, f['song_pow'], song_dur, video_dur, lo_s, hi_s)
        res = _search(song_env, video_env, wins, lo_s, hi_s)
        return res, _consensus(res, video_dur)

    lo, hi = lag_bounds(song_dur, video_dur)
    results, cons = run(lo, hi)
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
    out['n_windows'] = len(results)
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

    majority = cons['n_cluster'] >= max(MAJORITY_MIN, math.ceil(MAJORITY_FRAC * cons['n_valid']))
    flags += _result_flags(cons, majority, off_ms, song_dur, video_dur)
    out['status'] = _result_status(cons, majority, flags, wide)
    out['flags'] = flags
    return out


def _result_flags(cons, majority, off_ms, song_dur, video_dur):
    """Structural flags (edit/drift/low information/no majority) and the A8 sanity bound."""
    flags = []
    if cons['edit']:
        flags.append('edit_suspected')
    if cons['drift']:
        flags.append('drift_suspected')
    if cons['n_valid'] < MIN_VALID_WINDOWS:
        flags.append('low_information')
    if not majority:
        flags.append('no_majority')
    # A8 sanity
    if (off_ms < SANITY_LAG_MIN_MS or off_ms > (video_dur * 1000 - SANITY_VIDEO_TAIL_MS)
            or off_ms > (video_dur - song_dur) * 1000 + SANITY_SLACK_MS):
        flags.append('implausible_magnitude')
    return flags


def _result_status(cons, majority, flags, wide):
    """reject below CONF_REVIEW; ok only when confident, majority, tight and unflagged; else review."""
    conf = cons['conf']
    if conf < CONF_REVIEW:
        return 'reject'
    if (conf >= CONF_ACCEPT and majority and cons['spread_ms'] <= SPREAD_OK_MS
            and not (set(flags) - {'wide_search'}) and not wide):
        return 'ok'
    return 'review'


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


def reference_stems(song_path):
    """All files that make up what Clone Hero plays for this chart (T8).

    In a multitrack chart ``song.ogg`` is only the backing stem (often digital silence for most of the
    song); the instruments live in guitar/rhythm/bass/keys/drums[_N]/vocals[_N].ogg. The video carries the
    full mix, so the reference must be the sum of all stems. ``crowd`` and ``preview`` are not part of the
    mix. A file whose name is not a stem name (e.g. a standalone reference) is returned alone."""
    p = Path(song_path)
    if not STEM_RE.match(p.stem):
        return [p]
    stems = [f for f in p.parent.iterdir()
             if f.is_file() and f.suffix.lower() in AUDIO_EXTS and STEM_RE.match(f.stem)]
    # one file per stem name (prefer the extension order of AUDIO_EXTS), song first
    by_name = {}
    for f in sorted(stems, key=lambda f: AUDIO_EXTS.index(f.suffix.lower())):
        by_name.setdefault(f.stem.lower(), f)
    if p.stem.lower() not in by_name:
        by_name[p.stem.lower()] = p
    return sorted(by_name.values(), key=lambda f: (f.stem.lower() != 'song', f.stem.lower()))


def decode_reference(song_path, sr=SR):
    """Decode and sum all stems of the chart (see reference_stems). Returns (mono float32, duration_s)."""
    parts = []
    for f in reference_stems(song_path):
        try:
            try:
                x = decode_pcm(f, sr)
            except RuntimeError:        # one retry: transient pipe errors seen under parallel load
                x = decode_pcm(f, sr)
        except RuntimeError:
            if Path(f) == Path(song_path):
                raise
            continue                    # an undecodable extra stem is skipped; the rest still identifies the song
        parts.append(x)
    n = max(len(x) for x in parts)
    mix = np.zeros(n, np.float32)
    for x in parts:
        mix[:len(x)] += x
    return mix, n / sr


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
        song, sd = decode_reference(song_path)     # all stems summed (T8)
        vd = probe_duration(video_path)
        video = decode_pcm(video_path)
        return estimate_offset(song, video, SR, song_dur=sd or None, video_dur=vd or None)
    except Exception as e:  # decode failure etc. -> retried next run
        return dict(err, status='error', flags=['error'], error=str(e))


if __name__ == '__main__':
    import sys
    print(json.dumps({k: v for k, v in compute_offset_v2(sys.argv[1], sys.argv[2]).items()
                      if k != 'windows'}, indent=1))
