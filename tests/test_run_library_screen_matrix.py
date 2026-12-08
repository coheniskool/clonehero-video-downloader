"""Equivalence matrix for tools/run_library.screen_one() (SPEC-archify-fixes, COMP-a30f454e6b06).

screen_one() combines the metadata screen (or a duration-only check when no metadata was refetched)
with the audio fingerprint into one verdict per existing video. Every combination below was recorded
from the pre-refactor function into tests/golden/run_library_screen_matrix.json.

Re-record only after an intended change: UPDATE_GOLDEN=1 pytest tests/test_run_library_screen_matrix.py
"""
import importlib.util
import itertools
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_library_screen_matrix", ROOT / "tools" / "run_library.py")
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)

GOLDEN = Path(__file__).resolve().parent / "golden" / "run_library_screen_matrix.json"

ROWS = {
	"none": None,
	"clean": {"title": "Artist - Song (Official Video)", "channel": "Artist", "url": "https://y/clean", "duration": 205},
	"lyric": {"title": "Artist - Song (Lyrics)", "channel": "Lyric Hub", "url": "https://y/lyric"},
	"soft": {"title": "Artist - Song (Official Audio) [Remastered 4K]", "channel": "Artist - Topic", "duration": 200},
	"no_url": {"title": "Artist - Song", "channel": "x"},
}
VIDEO_DUR = {"unknown": None, "match": 201.0, "short": 150.0, "long": 420.0, "slightly_long": 250.0}
SONG_LEN = {"set": "200000", "missing": ""}
FINGERPRINT = {"none": None, "match": {"verdict": "match", "sim": 0.9, "lag_s": 0.1},
               "uncertain": {"verdict": "uncertain", "sim": 0.4, "lag_s": 2.0},
               "different": {"verdict": "different", "sim": 0.1, "lag_s": None}, "crash": "crash"}
META = {"none": None, "url": {"url": "https://y/meta", "title": "Meta Title"}, "junk": [1]}


def _cases():
	for row, vdur, slen, fp in itertools.product(ROWS, VIDEO_DUR, SONG_LEN, FINGERPRINT):
		yield row, vdur, slen, fp, True, True, "none"
	for row, has_audio, audio, meta in itertools.product(ROWS, (True, False), (True, False), META):
		yield row, "match", "set", "match", has_audio, audio, meta


def _run(tmp_path, monkeypatch, row, vdur, slen, fp, has_audio, audio, meta):
	folder = tmp_path / "Artist - Song"
	folder.mkdir()
	(folder / "song.ini").write_text(f"[song]\nname = Song\nartist = Artist\nsong_length = {SONG_LEN[slen]}\n")
	(folder / "video.mp4").write_bytes(b"v")
	if audio:
		(folder / "song.ogg").write_bytes(b"a")
	if META[meta] is not None:
		(folder / "video_meta.json").write_text(json.dumps(META[meta]))
	monkeypatch.setattr(rl, "_probe_duration", lambda p: VIDEO_DUR[vdur])
	monkeypatch.setattr(rl, "_has_audio", lambda v: has_audio)

	def fingerprint(*a, **k):
		if FINGERPRINT[fp] == "crash":
			raise RuntimeError("fpcalc not found")
		return FINGERPRINT[fp]

	monkeypatch.setattr(rl, "_fingerprint", fingerprint)
	refetch = {} if ROWS[row] is None else {os.path.normcase(os.path.abspath(folder)): ROWS[row]}
	out = rl.screen_one(folder, refetch, SimpleNamespace(cache=None))
	out["folder"] = Path(out["folder"]).name
	return out


def test_screen_one_matrix(tmp_path_factory, monkeypatch):
	actual = {}
	for i, case in enumerate(_cases()):
		key = "/".join(str(c) for c in case)
		with monkeypatch.context() as mp:
			actual[key] = _run(tmp_path_factory.mktemp(f"s{i}"), mp, *case)
	assert len(actual) > 250
	if os.environ.get("UPDATE_GOLDEN") or not GOLDEN.exists():
		GOLDEN.write_text(json.dumps(actual, indent=1, sort_keys=True), encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail("golden file was missing and has been written; re-run")
		return
	expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
	assert sorted(actual) == sorted(expected)
	changed = [k for k in expected if json.loads(json.dumps(actual[k])) != expected[k]]
	assert not changed, f"{len(changed)} cases changed, e.g. {changed[:5]}"
