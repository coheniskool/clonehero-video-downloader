"""Decision matrix for sync_apply.apply() (SPEC-archify-fixes, COMP-3edf46852102).

The measuring step (_measure: offset v2 + method B) is replaced by fixed results, so apply()'s
own logic -- existing value, earlier records, policy, hand-set/manual holds, dry run, backup,
write failure, record merge -- runs across every combination below in well under a second.

The expected outcomes were recorded from the pre-refactor apply() into
tests/golden/sync_apply_matrix.json. Re-record only after an intended change:
UPDATE_GOLDEN=1 pytest tests/test_sync_apply_matrix.py
"""
import itertools
import json
import os
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import backup_tools
import sync_apply

GOLDEN = Path(__file__).resolve().parent / "golden" / "sync_apply_matrix.json"

MEASURES = {
	"ok_agree": ({"status": "ok", "offset_ms": 1500.4, "confidence": 0.93, "spread_ms": 4.0, "flags": [],
	              "n_windows": 12, "n_cluster": 11}, {"status": "ok", "offset_ms": 1510.0}),
	"ok_noagree_strong": ({"status": "ok", "offset_ms": 1500.0, "confidence": 0.9, "spread_ms": 6.0, "flags": []},
	                      {"status": "ok", "offset_ms": 1700.0}),
	"ok_weak": ({"status": "ok", "offset_ms": 1500.0, "confidence": 0.72, "spread_ms": 6.0, "flags": []},
	            {"status": "failed"}),
	"ok_flagged": ({"status": "ok", "offset_ms": -800.0, "confidence": 0.95, "spread_ms": 3.0,
	                "flags": ["edit_suspected"]}, {"status": "ok", "offset_ms": -790.0}),
	"review": ({"status": "review", "offset_ms": 1500.0, "confidence": 0.6, "spread_ms": 30.0, "flags": ["no_majority"]}, {}),
	"silent": ({"status": "silent_video", "flags": ["silent_video"]}, {}),
	"reject": ({"status": "reject", "offset_ms": None, "confidence": 0.1, "flags": ["no_valid_windows"]}, {}),
	"error": ({"status": "error", "error": "ffmpeg crashed"}, {}),
	"no_offset": ({"status": "ok", "offset_ms": None, "confidence": 0.9}, {}),
}
EXISTING = {"absent": None, "zero": 0, "same": 1500, "near": 1520, "handset": 5000, "v1sig": 6464, "manual": 1700}
PRIOR = {
	"none": {},
	"v2_same": {"offset_v2": {"offset_ms": 1500, "conf": 0.91, "written_ms": 1500, "written_conf": 0.91}},
	"v2_other": {"offset_v2": {"offset_ms": 900, "conf": 0.88}},
	"manual": {"manual_offset_ms": 1700},
	"edition": {"edition_flag": "remaster", "url": "u"},
	"junk": [1, 2, 3],
}
EXTRAS = ["plain", "dry_run", "no_audio", "fingerprint_match", "fingerprint_different", "fingerprint_crash",
          "write_fails", "no_backup"]


def _cases():
	for m, e, p in itertools.product(MEASURES, EXISTING, PRIOR):
		yield m, e, p, "plain"
	for m, x in itertools.product(MEASURES, EXTRAS[1:]):
		yield m, "same", "v2_same", x
		yield m, "absent", "none", x


def _ini(existing):
	body = b"[song]\r\nname = T\r\nartist = A\r\n"
	return body if existing is None else body + b"video_start_time = %d\r\n" % existing


def _run_case(tmp_path, monkeypatch, measure, existing, prior, extra):
	folder = tmp_path / "Song"
	folder.mkdir()
	(folder / "song.ini").write_bytes(_ini(EXISTING[existing]))
	(folder / "video.mp4").write_bytes(b"v")
	(folder / "song.ogg").write_bytes(b"a")
	if PRIOR[prior] != {}:
		(folder / "video_meta.json").write_text(json.dumps(PRIOR[prior]), encoding="utf-8")

	a, b = MEASURES[measure]
	monkeypatch.setattr(sync_apply, "_measure", lambda audio, video, ctx: (dict(a), dict(b)))
	monkeypatch.setattr(sync_apply.offset_v2, "find_song_audio",
	                    lambda f: None if extra == "no_audio" else Path(f) / "song.ogg")
	verdicts = {"fingerprint_match": "match", "fingerprint_different": "different"}
	fake_screen = types.ModuleType("video_screen")

	def compare(audio, video, cache=None):
		if extra == "fingerprint_crash":
			raise RuntimeError("fpcalc missing")
		return {"verdict": verdicts.get(extra)}

	fake_screen.compare_audio_fingerprint = compare
	monkeypatch.setitem(sys.modules, "video_screen", fake_screen)
	if extra == "write_fails":
		monkeypatch.setattr(backup_tools, "write_video_start_time", lambda ini, value, session: "error")

	ctx = sync_apply.RunContext(
		backup=None if extra == "no_backup" else backup_tools.BackupSession(tmp_path / "backups", "t"),
		fingerprint=extra.startswith("fingerprint"))
	try:
		res = sync_apply.apply(folder, extra == "dry_run", ctx)
	except RuntimeError as exc:
		res = {"raised": str(exc)}
	d = res.get("decision")
	if d is not None:
		res["decision"] = [d.write, d.value, d.status, d.reason, d.existing_zero]
	meta_path = folder / "video_meta.json"
	meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else None
	if isinstance(meta, dict) and isinstance(meta.get("offset_v2"), dict):
		meta["offset_v2"].pop("updated_at", None)
	return {"result": res, "ini": (folder / "song.ini").read_bytes().decode("ascii"), "meta": meta}


def test_decision_matrix(tmp_path_factory, monkeypatch):
	actual = {}
	for i, case in enumerate(_cases()):
		with monkeypatch.context() as mp:
			actual["/".join(case)] = _run_case(tmp_path_factory.mktemp(f"c{i}"), mp, *case)
	assert len(actual) > 400
	if os.environ.get("UPDATE_GOLDEN") or not GOLDEN.exists():
		GOLDEN.parent.mkdir(parents=True, exist_ok=True)
		GOLDEN.write_text(json.dumps(actual, indent=1, sort_keys=True), encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail("golden file was missing and has been written; re-run")
		return
	expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
	assert sorted(actual) == sorted(expected)
	mismatched = [k for k in expected if json.loads(json.dumps(actual[k])) != expected[k]]
	assert not mismatched, f"{len(mismatched)} cases changed, e.g. {mismatched[:5]}"
