"""Equivalence matrix (floats to 9 places) for offset_v2 (SPEC-archify-fixes, COMP-8cc3b54de873, COMP-36a248412634).

offset_v2 is a calibrated algorithm (T8), so its refactor must not change its results.
Three sets of inputs, each hashed with floats rounded to 9 places and recorded from the pre-refactor
code into tests/golden/offset_v2_matrix.json:

1. _consensus() on 3000 seeded random window sets: clusters, outliers, edit steps, drift slopes,
   invalid windows, edge windows (with and without a video duration).
2. estimate_from_features() with _search/_consensus replaced by scripted results, so every
   flag/status rule (wide search, majority, low information, sanity bounds, thresholds) is hit.
3. estimate_offset() end to end on synthetic music: lags both ways, an edit, drift, silence,
   a too-short input and an unrelated song.

Re-record only after an intended change: UPDATE_GOLDEN=1 pytest tests/test_offset_v2_matrix.py
"""
import hashlib
import itertools
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import offset_v2 as ov
from test_offset_v2 import make_music, make_video

GOLDEN = Path(__file__).resolve().parent / "golden" / "offset_v2_matrix.json"


def _canon(obj):
	if isinstance(obj, dict):
		return {str(k): _canon(v) for k, v in sorted(obj.items())}
	if isinstance(obj, (list, tuple, np.ndarray)):
		return [_canon(v) for v in obj]
	if isinstance(obj, (bool, np.bool_)):
		return bool(obj)
	if isinstance(obj, (int, np.integer)):
		return int(obj)
	if isinstance(obj, (float, np.floating)):
		# 9 places: LAPACK/FFT rounding differs between platforms in the last digits
		return repr(round(float(obj), 9) + 0.0)  # + 0.0 folds -0.0 into 0.0
	return obj


def _digest(obj):
	return hashlib.sha1(json.dumps(_canon(obj)).encode()).hexdigest()[:16]


def _random_windows(rng):
	n = int(rng.integers(0, 12))
	base = rng.uniform(-5, 5)
	mode = rng.choice(["clean", "edit", "drift", "noise"])
	slope = rng.uniform(-0.002, 0.002) if mode == "drift" else 0.0
	out = []
	for i in range(n):
		t0 = int(i * rng.integers(1500, 4000))
		valid = bool(rng.random() > 0.15)
		lag = base + slope * t0 * ov.FRAME_S
		if mode == "edit" and i > n // 2:
			lag += rng.choice([-1, 1]) * rng.uniform(0.3, 2.0)
		if mode == "noise" or rng.random() < 0.2:
			lag = rng.uniform(-30, 30)
		lag += rng.normal(0, 0.004)
		has_lag = valid and rng.random() > 0.05
		out.append(dict(t0=t0, wf=5000, t_s=t0 * ov.FRAME_S, valid=valid,
		                lag_s=float(lag) if has_lag else None,
		                rho=float(rng.uniform(0, 0.9)) if has_lag else 0.0,
		                margin=float(rng.uniform(0, 0.4)) if has_lag else 0.0, rms_db=-20.0))
	return out


def _consensus_cases():
	rng = np.random.default_rng(1208)
	for i in range(3000):
		wins = _random_windows(rng)
		video_dur = None if i % 3 == 0 else float(rng.uniform(20, 400))
		yield f"cons/{i}", ov._consensus(wins, video_dur)


CONS_GRID = {
	"conf": [0.0, 0.39, 0.41, 0.69, 0.71, 0.95],
	"offset_s": [None, -40.0, -1.5, 0.0, 2.25, 150.0],
	"n_valid": [2, 6],
	"n_cluster": [1, 5],
	"spread_ms": [3.0, 25.0],
	"edit": [False, True],
	"drift": [False, True],
	"slope": [None, 0.4],
}


def _estimate_cases(monkeypatch):
	f = dict(song_len_s=200.0, video_len_s=210.0, video_rms_db=-20.0, song_env=np.zeros(10),
	         video_env=np.zeros(10), song_pow=np.zeros(10))
	yield "est/silent", ov.estimate_from_features(dict(f, video_rms_db=-90.0))
	yield "est/empty", ov.estimate_from_features(dict(f, video_len_s=0))
	yield "est/short", ov.estimate_from_features(dict(f, song_env=None))
	monkeypatch.setattr(ov, "place_windows", lambda *a: [])
	results = [dict(t_s=1.0, valid=True, lag_s=0.5, rho=0.6, margin=0.2, rms_db=-20.0),
	           dict(t_s=2.0, valid=False, lag_s=None, rho=0.0, margin=0.0, rms_db=-60.0)]
	monkeypatch.setattr(ov, "_search", lambda *a: results)
	keys = list(CONS_GRID)
	for i, combo in enumerate(itertools.product(*CONS_GRID.values())):
		c = dict(zip(keys, combo))
		cons = dict(conf=c["conf"], offset_s=c["offset_s"], n_valid=c["n_valid"], n_cluster=c["n_cluster"],
		            spread_ms=c["spread_ms"], edit=c["edit"], drift=c["drift"], slope_ms_per_s=c["slope"])
		wide = dict(cons, conf=(c["conf"] + 0.3) if i % 2 else c["conf"] / 2, offset_s=1.0)
		seq = [cons, wide]
		monkeypatch.setattr(ov, "_consensus", lambda res, vd, seq=seq: seq.pop(0) if len(seq) > 1 else seq[0])
		durs = [(None, None), (200.0, 150.0)][i % 2]
		yield f"est/{i}", ov.estimate_from_features(f, *durs)


def _signal_cases():
	song = make_music(3, dur=90.0)
	other = make_music(8, dur=90.0)
	sr = ov.SR
	edit = np.concatenate([make_video(song, 1200)[: 45 * sr], make_video(song, 2400)[45 * sr + int(1.2 * sr):]])
	idx = np.arange(0, len(song) * 1.002 - 1) / 1.002
	drift = np.interp(idx, np.arange(len(song)), song).astype(np.float32)
	videos = {"lag+1500": make_video(song, 1500), "lag-2200": make_video(song, -2200), "lag0": song,
	          "edit": edit, "drift": drift, "silent": np.zeros(sr * 30, np.float32), "short": song[: sr],
	          "unrelated": other}
	for name, video in videos.items():
		yield f"sig/{name}", ov.estimate_offset(song, video)
	yield "sig/durs", ov.estimate_offset(song, make_video(song, 800), song_dur=95.0, video_dur=80.0)


def test_offset_v2_matrix(monkeypatch):
	actual = {}
	for key, result in itertools.chain(_consensus_cases(), _estimate_cases(monkeypatch)):
		actual[key] = _digest(result)
	monkeypatch.undo()
	for key, result in _signal_cases():
		actual[key] = _digest(result)
	assert len(actual) > 4000
	if os.environ.get("UPDATE_GOLDEN") or not GOLDEN.exists():
		GOLDEN.write_text(json.dumps(actual, indent=0, sort_keys=True), encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail("golden file was missing and has been written; re-run")
		return
	expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
	assert sorted(actual) == sorted(expected)
	changed = [k for k in expected if actual[k] != expected[k]]
	assert not changed, f"{len(changed)} results changed, e.g. {changed[:5]}"
