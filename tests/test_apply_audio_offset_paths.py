"""Every branch of apply_audio_offset() (SPEC-archify-fixes, COMP-2a48baf1bd81).

Written against the pre-refactor function and kept as a regression guard: each case pins the
printed message, the return value and what gets persisted to video_meta.json.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ch_apply_offset_paths", REPO_ROOT / "CH-VideoScript.py")
CH = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CH)


@pytest.fixture
def v1(monkeypatch, tmp_path):
	"""A song folder plus fakes for the v1 offset pipeline; returns (folder, saved-metadata list)."""
	(tmp_path / "video.mp4").write_bytes(b"v")
	(tmp_path / "song.ogg").write_bytes(b"a")
	(tmp_path / "song.ini").write_text("[Song]\nsong_length = 200000\nvideo_start_time = 0\n", encoding="utf-8")
	saved = []
	monkeypatch.setattr(CH, "USE_SYNC_V2", False)
	monkeypatch.setattr(CH, "OFFSET_SUPPORT", True)
	monkeypatch.setattr(CH, "is_offset_settled", lambda f: False)
	monkeypatch.setattr(CH, "probe_frame_rate", lambda p: False)
	monkeypatch.setattr(CH, "extract_audio", lambda v, w: True)
	monkeypatch.setattr(CH, "compute_offset", lambda a, w: {"offset_ms": 1500, "confidence_ratio": 9.0, "status": "ok"})
	monkeypatch.setattr(CH, "load_edition_flag", lambda f: None)
	monkeypatch.setattr(CH, "save_offset_metadata", lambda f, **kw: saved.append(kw))
	return tmp_path, saved


def _run(capsys, folder, dry_run=False):
	result = CH.apply_audio_offset(str(folder), dry_run=dry_run)
	return result, capsys.readouterr().out


def test_no_offset_support(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "OFFSET_SUPPORT", False)
	assert _run(capsys, v1[0]) == (False, "")


def test_already_settled(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "is_offset_settled", lambda f: True)
	assert _run(capsys, v1[0]) == (False, "")
	assert v1[1] == []


def test_no_video(v1, capsys):
	(v1[0] / "video.mp4").unlink()
	assert _run(capsys, v1[0]) == (False, "")


@pytest.mark.parametrize("dry_run", [False, True])
def test_no_reference_audio(v1, capsys, dry_run):
	(v1[0] / "song.ogg").unlink()
	result, out = _run(capsys, v1[0], dry_run)
	assert result is False
	assert "no usable full-mix audio" in out
	assert v1[1] == ([] if dry_run else [dict(offset_ms=0, confidence=0.0, status="no_reference_audio")])


def test_vfr_reencoded_then_written(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "probe_frame_rate", lambda p: True)
	monkeypatch.setattr(CH, "reencode_to_cfr", lambda p: True)
	result, out = _run(capsys, v1[0])
	assert result is True
	assert "re-encoding to constant frame rate" in out and "Re-encoded video.mp4" in out
	assert v1[1][-1]["status"] == "written"


def test_vfr_reencode_fails(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "probe_frame_rate", lambda p: True)
	monkeypatch.setattr(CH, "reencode_to_cfr", lambda p: False)
	result, out = _run(capsys, v1[0])
	assert result is False
	assert "CFR re-encode failed for video.mp4" in out
	assert v1[1] == [dict(offset_ms=0, confidence=0.0, status="error")]


def test_vfr_dry_run_skips_reencode(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "probe_frame_rate", lambda p: True)
	monkeypatch.setattr(CH, "reencode_to_cfr", lambda p: pytest.fail("re-encoded in a dry run"))
	result, out = _run(capsys, v1[0], dry_run=True)
	assert result is False
	assert "would re-encode to constant frame rate (skipped)" in out
	assert "[dry-run] Would set video_start_time = 1500" in out


@pytest.mark.parametrize("dry_run", [False, True])
def test_extract_fails(monkeypatch, v1, capsys, dry_run):
	monkeypatch.setattr(CH, "extract_audio", lambda v, w: False)
	result, out = _run(capsys, v1[0], dry_run)
	assert result is False
	assert "ffmpeg could not extract audio from video.mp4" in out
	assert v1[1] == ([] if dry_run else [dict(offset_ms=0, confidence=0.0, status="error")])


@pytest.mark.parametrize("dry_run", [False, True])
def test_low_confidence_result(monkeypatch, v1, capsys, dry_run):
	monkeypatch.setattr(CH, "compute_offset",
	                    lambda a, w: {"offset_ms": 42, "confidence_ratio": 1.25, "status": "low_confidence"})
	result, out = _run(capsys, v1[0], dry_run)
	assert result is False
	assert "Skipping offset detection: low_confidence (confidence=1.25)" in out
	assert v1[1] == ([] if dry_run else [dict(offset_ms=42, confidence=1.25, status="low_confidence")])


def test_bad_song_length_disables_magnitude_check(monkeypatch, v1, capsys):
	(v1[0] / "song.ini").write_text("[Song]\nsong_length = abc\n", encoding="utf-8")
	monkeypatch.setattr(CH, "compute_offset", lambda a, w: {"offset_ms": 190000, "confidence_ratio": 9.0, "status": "ok"})
	result, out = _run(capsys, v1[0])
	assert result is True
	assert v1[1][-1]["status"] == "written"


def test_patch_fails(monkeypatch, v1, capsys):
	monkeypatch.setattr(CH, "patch_song_ini", lambda f, o: None)
	result, out = _run(capsys, v1[0])
	assert result is False
	assert out == ""
	assert v1[1] == [dict(offset_ms=1500, confidence=9.0, status="error")]


def test_written(v1, capsys):
	result, out = _run(capsys, v1[0])
	assert result is True
	assert out == "  Detected audio offset 1500ms (confidence=9.00); updated song.ini\n"
	assert "video_start_time = 1500" in (v1[0] / "song.ini").read_text(encoding="utf-8")


def test_temp_wav_removed(v1, capsys):
	(v1[0] / "_offset_temp.wav").write_bytes(b"left over")
	_run(capsys, v1[0])
	assert not (v1[0] / "_offset_temp.wav").exists()


# ---- v2 path: only the reporting lives in CH-VideoScript.py
def _v2(monkeypatch, result):
	calls = []

	class FakeSync:
		@staticmethod
		def apply(folder, dry_run, ctx):
			calls.append((Path(folder).name, dry_run, ctx))
			return result

		@staticmethod
		def default_run_ctx():
			return "DEFAULT_CTX"

	monkeypatch.setattr(CH, "sync_apply", FakeSync)
	monkeypatch.setattr(CH, "USE_SYNC_V2", True)
	return calls


def test_v2_dry_run_reports_decision(monkeypatch, tmp_path, capsys):
	d = SimpleNamespace(status="held_manual", reason="set by hand")
	calls = _v2(monkeypatch, {"decision": d, "offset_ms": 12.5, "confidence": 0.9, "written": False})
	assert CH.apply_audio_offset(str(tmp_path), dry_run=True) is False
	assert capsys.readouterr().out == "  [dry-run] v2 offset 12.5 conf=0.90: held_manual (set by hand) -- not written.\n"
	assert calls == [(tmp_path.name, True, None)]


def test_v2_written(monkeypatch, tmp_path, capsys):
	calls = _v2(monkeypatch, {"decision": SimpleNamespace(status="written", reason="ok"), "confidence": 0.95, "written": True})
	assert CH.apply_audio_offset(str(tmp_path)) is True
	assert capsys.readouterr().out == f"  Offset v2 written for {tmp_path.name} (confidence=0.95).\n"
	assert calls == [(tmp_path.name, False, "DEFAULT_CTX")]


def test_v2_not_written(monkeypatch, tmp_path, capsys):
	_v2(monkeypatch, {"decision": SimpleNamespace(status="review", reason="no cross-check"), "written": False})
	assert CH.apply_audio_offset(str(tmp_path), run_ctx="CTX") is False
	assert capsys.readouterr().out == "  Offset v2 not written: review (no cross-check).\n"


def test_v2_error_without_decision(monkeypatch, tmp_path, capsys):
	_v2(monkeypatch, {"decision": None, "written": False})
	assert CH.apply_audio_offset(str(tmp_path)) is False
	assert capsys.readouterr().out == ""
