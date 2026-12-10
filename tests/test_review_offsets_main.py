"""Characterization tests for tools/review_offsets.main() (SPEC-archify-fixes, COMP-70d62d6c0d5f).

The interactive review loop had no tests. Rendering, playback, saving and the keyboard are replaced by
recording fakes, and each scenario's full transcript (printed lines, calls, verdict CSV) was recorded
from the pre-refactor main() into tests/golden/review_offsets/.

Re-record only after an intended change: UPDATE_GOLDEN=1 pytest tests/test_review_offsets_main.py
"""
import builtins
import io
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import review_offsets as ro

GOLDEN = Path(__file__).resolve().parent / "golden" / "review_offsets"

SONGS = [
	{"folder": "L:/Songs/Broken Song", "before": 0, "after": 400},
	{"folder": "L:/Songs/Nudge Me", "before": -1000, "after": -900},
	{"folder": "L:/Songs/Save Fails", "before": 0, "after": 250},
	{"folder": "L:/Songs/Bad One", "before": None, "after": 120},
	{"folder": "L:/Songs/Quit Here", "before": 50, "after": 60},
	{"folder": "L:/Songs/Never Reached", "before": 1, "after": 2},
]


class Harness:
	def __init__(self, monkeypatch, tmp_path, keys, songs=SONGS, render_fails=(), results_exists=False):
		self.log, self.keys = [], list(keys)
		log = self.log
		self.results = tmp_path / "offset-review.csv"
		if results_exists:
			self.results.write_bytes(b"verdict,old_ms,new_ms,folder\r\nold,1,2,x\r\n")  # no newline translation
		monkeypatch.setattr(ro, "RESULTS", self.results)
		monkeypatch.setattr(ro, "load_written", lambda names: log.append(f"load_written {names}") or [dict(s) for s in songs])

		def read_existing(ini):
			name = Path(ini).parent.name
			if name == "Bad One":
				return None
			return {"Nudge Me": -900, "Save Fails": 250, "Quit Here": 60}.get(name, 0)

		monkeypatch.setattr(ro.sync_apply, "read_existing_offset", read_existing)

		def load_notes(folder, part):
			if "Broken" in folder:
				raise ValueError("notes.chart unreadable")
			return part or "guitar", [(12.5, 0), (13.0, 1)]

		monkeypatch.setattr(ro, "load_notes", load_notes)

		def render(folder, offset, start, out, notes, part, game_audio=False):
			log.append(f"render {Path(folder).name} offset={offset} start={start:.3f} game={game_audio} part={part}")
			if Path(folder).name in render_fails:
				raise RuntimeError("ffmpeg died")
			Path(out).write_bytes(b"x" * (10 + len(log)))

		monkeypatch.setattr(ro, "render", render)
		monkeypatch.setattr(ro, "play", lambda clip, title: log.append(f"play {title!r}"))

		class Session:
			run_dir = "BACKUPS/review-1"

			def __init__(self, root, run_id):
				log.append(f"BackupSession {root} {run_id.split('-')[0]}")

		monkeypatch.setattr(ro.backup_tools, "BackupSession", Session)
		monkeypatch.setattr(ro.backup_tools, "new_run_id", lambda: "RUNID")

		def save(folder, value, session):
			log.append(f"save {Path(folder).name} {value}")
			if "Save Fails" in folder:
				raise OSError("disk is read-only")

		monkeypatch.setattr(ro, "save_offset", save)

		def fake_input(prompt=""):
			if not self.keys:
				raise AssertionError(f"no scripted key for prompt {prompt!r}")
			key = self.keys.pop(0)
			print(f"{prompt}<{key}>")
			return key

		monkeypatch.setattr(builtins, "input", fake_input)
		monkeypatch.setattr(sys.stdout, "reconfigure", lambda **kw: None, raising=False)

	def run(self, *argv):
		out = io.StringIO()
		old = sys.argv
		sys.argv = ["review_offsets.py", *argv]
		try:
			with redirect_stdout(out):
				out.reconfigure = lambda **kw: None
				ro.main()
		finally:
			sys.argv = old
		csv_text = self.results.read_text(encoding="utf-8") if self.results.exists() else "(no results file)\n"
		text = out.getvalue().replace(str(self.results), "<RESULTS>")
		return f"--- stdout ---\n{text}--- calls ---\n" + "\n".join(self.log) + f"\n--- results ---\n{csv_text}"


def _check(name, text):
	path = GOLDEN / f"{name}.txt"
	if os.environ.get("UPDATE_GOLDEN") or not path.exists():
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail(f"golden file {path.name} was missing and has been written; re-run")
		return
	assert text == path.read_text(encoding="utf-8")


def test_full_review_session(monkeypatch, tmp_path):
	keys = ["+", "-50", "r", "g", "o", "x", "y", "w", "w", "y",    # Nudge Me: nudge, replay, unsaved y, save twice, y
	        "w", "+", "w", "s",                                   # Save Fails: nothing to save, nudge, save fails, skip
	        "n",                                                  # Bad One: verdict bad
	        "q"]                                                  # Quit Here
	_check("full_session", Harness(monkeypatch, tmp_path, keys).run())


def test_named_songs_with_start_time_part_and_existing_results(monkeypatch, tmp_path):
	songs = [{"folder": "L:/Songs/Nudge Me", "before": -4000, "after": -900}]
	h = Harness(monkeypatch, tmp_path, ["-5000", "y", "w", "y"], songs=songs, results_exists=True)
	_check("named_at_part", h.run("Nudge", "Other", "--at", "2.5", "--part", "drums", "--backup-root", "B:/bk"))


def test_render_only(monkeypatch, tmp_path):
	_check("render_only", Harness(monkeypatch, tmp_path, []).run("--render-only"))


def test_render_failure_moves_to_next_song(monkeypatch, tmp_path):
	h = Harness(monkeypatch, tmp_path, ["y", "s", "s", "q"], render_fails={"Nudge Me"})
	_check("render_failure", h.run())
