"""Characterization tests for CH-VideoScript.main() (SPEC-archify-fixes, COMP-c1b894618585).

main() had no tests. Before refactoring it, these tests record exactly what it does today:
every line it prints and every call it makes to the functions that touch the network or
the library (search, download, offset, song.ini patch). The recordings live in
tests/golden/main/*.txt; a refactor must reproduce them byte for byte.

Everything that would touch YouTube, the Google Sheet or real files is replaced by fakes,
so these run offline in a fraction of a second.

To re-record after an *intended* behaviour change: UPDATE_GOLDEN=1 pytest tests/test_main_characterization.py
"""

import builtins
import importlib.util
import io
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = Path(__file__).resolve().parent / "golden" / "main"


def _load_ch():
	spec = importlib.util.spec_from_file_location("ch_video_script_main_char", REPO_ROOT / "CH-VideoScript.py")
	module = importlib.util.module_from_spec(spec)
	with redirect_stdout(io.StringIO()):
		spec.loader.exec_module(module)
	return module


FOLDERS = [
	"Artist A - Song One",       # search: high confidence -> download -> measured offset
	"Artist B - Song Two",       # sheet row with URL + numeric offset
	"Artist C - Song Three",     # sheet row with URL, offset already settled
	"Artist D - Song Four",      # sheet row with URL, blank offset -> measured offset
	"Artist E - Low One",        # low confidence -> review picks candidate 2
	"Artist F - Low Two",        # low confidence -> review: bad input, bad url, good url
	"Artist G - Low Three",      # low confidence -> review: n
	"Artist H - Existing",       # high confidence, existing video with higher confidence -> keep
	"Artist I - Replace",        # high confidence, existing video lower -> replace, download fails
	"Song Only",                 # no artist in folder name
	"Artist J - Search Fails",   # search raises -> no rated video
	"Artist K - Low Existing",   # low confidence -> y, but existing video is better
	"Artist L - Low Fails",      # low confidence -> 1, download fails
	"Artist M - Low Sheet",      # sheet row; only low when threshold > 95
	"Some Song [dup1]",          # skipped: duplicate
	"_needs_review",             # skipped: review dir
	"2x Bass Pedal",             # skipped: can't parse
]

SHEET_ROWS = [
	{"Artist": "Artist B", "Song": "Song Two", "Video URL": "https://www.youtube.com/watch?v=sheetB", "Offset": "120"},
	{"Artist": "Artist C", "Song": "Song Three", "Video URL": "https://www.youtube.com/watch?v=sheetC", "Offset": "-50"},
	{"Artist": "Artist D", "Song": "Song Four", "Link": "watch: https://youtu.be/sheetD.", "Offset": ""},
	{"Artist": "Artist M", "Song": "Low Sheet", "Video URL": "https://youtu.be/sheetM", "Offset": "300ms"},
	{"Artist": "Artist N", "Song": "Not In Library", "Video URL": "https://youtu.be/none", "Offset": "1"},
	{"Artist": "Artist E", "Song": "Low One", "Video URL": "no link yet", "Offset": "5"},
]

SEARCH_CONF = {
	"Song One": [90, 60],
	"Song Two": [88],
	"Song Three": [87],
	"Song Four": [86],
	"Low One": [50, 40, 30],
	"Low Two": [45],
	"Low Three": [20, 10],
	"Existing": [80],
	"Replace": [91],
	"Song Only": [75],
	"Low Existing": [55],
	"Low Fails": [52, 51],
	"Low Sheet": [60],
}

EXISTING = {"Artist H - Existing": 85, "Artist I - Replace": 60, "Artist K - Low Existing": 99}
SETTLED = {"Artist C - Song Three", "Artist M - Low Sheet"}
DOWNLOAD_FAILS = {"Artist I - Replace", "Artist L - Low Fails"}


class OutOfInputs(BaseException):
	"""BaseException so main()'s `except Exception` can't swallow a scripting mistake."""


class Harness:
	"""Installs fakes on a fresh CH module and records every call they receive."""

	def __init__(self, monkeypatch, tmp_path, ch, *, sheet_rows=SHEET_ROWS, sheet_error=False,
	             answers=None, typed=None, isatty=False, msvcrt=None, interrupt_on=None, error_on=None,
	             settled=SETTLED, patch_returns_none=(), search_interrupt_on=None, vanish=(), folders=FOLDERS):
		self.ch, self.log = ch, []
		self.lib = tmp_path / "lib"
		self.lib.mkdir()
		for name in folders:
			(self.lib / name).mkdir()
		(self.lib / "not_a_folder.txt").write_text("x")
		# answers: {song folder: [answers in order]} for the review prompt; "_other" for any other prompt
		self._answers = {k: list(v) for k, v in (answers or {}).items()}
		self._typed = list(typed or [])
		log = self.log

		def rec(name, *args, **kwargs):
			args = [Path(a).name if isinstance(a, str) and str(self.lib) in a else a for a in args]
			kwargs = {k: (Path(v).name if isinstance(v, str) and str(self.lib) in v else v) for k, v in kwargs.items()}
			log.append(f"CALL {name} {args} {sorted(kwargs.items())}")

		def load_sheet_rows():
			rec("load_sheet_rows")
			if sheet_error:
				raise RuntimeError("sheet offline")
			return [dict(r) for r in sheet_rows]

		def search(query, artist, title, song_folder=None, **kw):
			rec("search_youtube_candidates", query, artist, title, song_folder=song_folder)
			if "Search Fails" in title:
				raise RuntimeError("network down")
			if search_interrupt_on and search_interrupt_on in title:
				raise KeyboardInterrupt
			for name in vanish:      # folder deleted while the run was going; can't be re-created
				if (self.lib / name).exists():
					(self.lib / name).rmdir()
			return [{"url": f"https://www.youtube.com/watch?v={title.replace(' ', '')}{i}",
			         "title": f"{artist} - {title} (cand {i})", "confidence": c, "reason": f"reason {i}"}
			        for i, c in enumerate(SEARCH_CONF.get(title, []), 1)]

		def download(url, folder, conf, title=None):
			rec("download_video_if_needed", url, folder, conf, title=title)
			name = Path(folder).name
			if interrupt_on == name:
				raise KeyboardInterrupt
			if error_on == name:
				raise ValueError("disk full")
			return name not in DOWNLOAD_FAILS

		def has_existing(folder):
			name = Path(folder).name
			return (True, Path(folder) / "video.mp4") if name in EXISTING else (False, None)

		def patch_ini(folder, offset):
			rec("patch_song_ini", folder, offset)
			return None if Path(folder).name in patch_returns_none else Path(folder) / "song.ini"

		def fake_input(prompt=""):
			log.append(f"INPUT {prompt!r}")
			key = "_other"
			if "Download this video?" in prompt or "Enter YouTube URL" in prompt:
				key = sys.stdout.getvalue().rsplit("Song folder: ", 1)[1].split("\n", 1)[0]
			queue = self._answers.get(key)
			if not queue:
				raise OutOfInputs(f"no scripted answer for {key!r} at prompt {prompt!r}")
			answer = queue.pop(0)
			print(f"<typed {answer!r}>")
			return answer

		def poll(buffer):
			line = self._typed.pop(0) if self._typed else None
			log.append(f"POLL -> {line!r}")
			return "", line

		monkeypatch.setattr(ch, "load_sheet_rows", load_sheet_rows)
		monkeypatch.setattr(ch, "search_youtube_candidates", search)
		monkeypatch.setattr(ch, "download_video_if_needed", download)
		monkeypatch.setattr(ch, "has_existing_video", has_existing)
		monkeypatch.setattr(ch, "load_existing_video_confidence", lambda f: EXISTING.get(Path(f).name))
		monkeypatch.setattr(ch, "is_offset_settled", lambda f: Path(f).name in settled)
		monkeypatch.setattr(ch, "patch_song_ini", patch_ini)
		monkeypatch.setattr(ch, "save_offset_metadata", lambda f, **kw: rec("save_offset_metadata", f, **kw))
		monkeypatch.setattr(ch, "apply_audio_offset", lambda f, dry_run=False: rec("apply_audio_offset", f, dry_run=dry_run))
		monkeypatch.setattr(ch, "scan_and_fix_video_library", lambda h: rec("scan_and_fix_video_library", h))
		monkeypatch.setattr(ch, "scan_and_fix_chart_library", lambda h, dry_run=False: rec("scan_and_fix_chart_library", h, dry_run=dry_run))
		monkeypatch.setattr(ch, "enrich_song_ini_metadata_library", lambda h, dry_run=False: rec("enrich_song_ini_metadata_library", h, dry_run=dry_run))
		# deterministic "random" sample: the first N entries
		monkeypatch.setattr(ch, "select_random_sample", lambda items, sample_size=3: list(items[:sample_size]))
		monkeypatch.setattr(ch, "poll_typed_confidence", poll)
		monkeypatch.setattr(ch, "msvcrt", msvcrt)
		monkeypatch.setattr(ch.sys.stdin, "isatty", lambda: isatty, raising=False)
		monkeypatch.setattr(builtins, "input", fake_input)
		real_makedirs = os.makedirs

		def makedirs(path, *a, **kw):
			if Path(path).name in vanish:
				raise PermissionError(f"access denied: {Path(path).name}")
			return real_makedirs(path, *a, **kw)

		monkeypatch.setattr(ch.os, "makedirs", makedirs)
		monkeypatch.chdir(tmp_path)

	def run(self, *argv, library=None):
		lib = str(self.lib) if library is None else library
		sys_argv = ["CH-VideoScript.py", "--library-path", lib, *argv]
		out = io.StringIO()
		exit_code = None
		old_argv = sys.argv
		sys.argv = sys_argv
		try:
			with redirect_stdout(out):
				try:
					self.ch.main()
				except SystemExit as exc:
					exit_code = exc.code
				except KeyboardInterrupt:
					exit_code = "KeyboardInterrupt (not caught by main)"
		finally:
			sys.argv = old_argv
		text = out.getvalue().replace(str(self.lib), "<LIB>")
		if library is not None:
			text = text.replace(library, "<PATH>")
		calls = "\n".join(self.log)
		return _posix_paths(f"exit={exit_code}\n--- stdout ---\n{text}--- calls ---\n{calls}\n")


def _posix_paths(text):
	"""Write paths under <LIB>/<PATH> with "/", so one golden file serves Windows and Linux."""
	return re.sub(r"<(?:LIB|PATH)>[^\n'\"]*", lambda m: re.sub(r"\\+", "/", m[0]), text)


def _check(name, transcript):
	path = GOLDEN_DIR / f"{name}.txt"
	if os.environ.get("UPDATE_GOLDEN") or not path.exists():
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(transcript, encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail(f"golden file {path.name} was missing and has been written; re-run")
		return
	assert transcript == path.read_text(encoding="utf-8")


@pytest.fixture
def ch():
	return _load_ch()


def test_full_run_with_partial_sample_and_review(monkeypatch, tmp_path, ch):
	# --sample-size 3: some folders rated during sampling, the rest searched in the main loop
	h = Harness(monkeypatch, tmp_path, ch, answers={
		"Artist E - Low One": ["2"],
		"Artist F - Low Two": ["x", "url", "not-a-url", "url", "https://youtu.be/custom"],
		"Artist G - Low Three": ["n"],
		"Artist K - Low Existing": ["y"],
		"Artist L - Low Fails": ["9", "1"],
	})
	_check("full_run_sample3", h.run("--no-interactive", "--threshold", "70", "--sample-size", "3", "--skip-library-scan"))


def test_full_run_everything_sampled_dry_run_high_threshold(monkeypatch, tmp_path, ch):
	# Cochran sample covers every folder; threshold 99 sends even sheet matches (95) to review,
	# so the review path's sheet-offset branch runs (dry run: nothing written). Library scan runs.
	h = Harness(monkeypatch, tmp_path, ch, answers={
		"Artist A - Song One": ["y"], "Artist B - Song Two": ["y"], "Artist C - Song Three": ["y"],
		"Artist D - Song Four": ["y"], "Artist E - Low One": ["n"], "Artist F - Low Two": ["n"],
		"Artist G - Low Three": ["n"], "Artist H - Existing": ["y"], "Artist I - Replace": ["y"],
		"Song Only": ["3", "y"], "Artist K - Low Existing": ["n"], "Artist L - Low Fails": ["n"],
		"Artist M - Low Sheet": ["y"],
	})
	_check("full_run_all_sampled_dry_run", h.run("--no-interactive", "--threshold", "99", "--dry-run"))


def test_review_sheet_offset_written_and_patch_failure(monkeypatch, tmp_path, ch):
	# Nothing settled: review "y" on sheet rows writes the sheet offset; Song Three's patch fails.
	h = Harness(monkeypatch, tmp_path, ch, settled=set(), patch_returns_none={"Artist C - Song Three"},
	            answers={"Artist B - Song Two": ["y"], "Artist C - Song Three": ["y"],
	                     "Artist D - Song Four": ["y"], "Artist M - Low Sheet": ["y"],
	                     **{f: ["n"] for f in FOLDERS if f not in (
	                         "Artist B - Song Two", "Artist C - Song Three", "Artist D - Song Four",
	                         "Artist M - Low Sheet")}})
	_check("review_sheet_offsets", h.run("--no-interactive", "--threshold", "96", "--skip-library-scan",
	                                     "--sample-size", "2"))


def test_sheet_unavailable(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, sheet_error=True, answers={f: ["n"] for f in FOLDERS})
	_check("sheet_unavailable", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1"))


def test_typed_confidence_ends_sampling_early(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, isatty=True, msvcrt=object(),
	            typed=[None, "", "abc", "150", "60"], answers={f: ["n"] for f in FOLDERS})
	_check("typed_confidence", h.run("--skip-library-scan"))


def test_interactive_threshold_prompt(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, isatty=True, msvcrt=None,
	            answers={"_other": ["abc", "101", "40"], **{f: ["n"] for f in FOLDERS}})
	_check("interactive_threshold", h.run("--skip-library-scan", "--sample-size", "2"))


def test_high_confidence_sheet_offsets(monkeypatch, tmp_path, ch):
	# Only 1 folder sampled, so sheet rows take the main-loop path: offsets written / patch fails.
	h = Harness(monkeypatch, tmp_path, ch, settled=set(), patch_returns_none={"Artist C - Song Three"},
	            answers={f: ["n"] for f in FOLDERS})
	_check("high_conf_sheet_offsets", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1"))


def test_high_confidence_sheet_offsets_dry_run(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, answers={f: ["n"] for f in FOLDERS})
	_check("high_conf_sheet_offsets_dry_run", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1",
	                                                "--dry-run"))


def test_review_sheet_offsets_dry_run_and_settled(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, answers={f: ["y"] for f in FOLDERS})
	_check("review_sheet_offsets_dry_run", h.run("--no-interactive", "--threshold", "96", "--skip-library-scan",
	                                             "--sample-size", "1", "--dry-run"))


def test_malformed_sheet_rows_are_ignored(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, sheet_rows=[{"Artist": 5, "Song": "Song Two"}],
	            answers={f: ["n"] for f in FOLDERS})
	_check("malformed_sheet", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1"))


def test_folders_that_vanish_mid_run(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, vanish={"Song Only", "Artist G - Low Three"},
	            answers={"Artist G - Low Three": ["y"], **{f: ["n"] for f in FOLDERS if f != "Artist G - Low Three"}})
	_check("vanishing_folders", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1"))


def test_interrupt_during_main_loop_search(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, search_interrupt_on="Low Two")
	_check("search_interrupt", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "1"))


def test_interrupt_during_sampling_is_not_caught(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, search_interrupt_on="Song Two")
	_check("sampling_interrupt", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "3"))


def test_empty_library(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, folders=[])
	_check("empty_library", h.run("--no-interactive", "--skip-library-scan"))


def test_keyboard_interrupt_prints_partial_summary(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, interrupt_on="Artist D - Song Four")
	_check("keyboard_interrupt", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "2"))


def test_unexpected_error_prints_partial_summary(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, error_on="Artist B - Song Two")
	_check("unexpected_error", h.run("--no-interactive", "--skip-library-scan", "--sample-size", "2"))


@pytest.mark.parametrize("flag", ["--scan-chart-names", "--enrich-metadata"])
@pytest.mark.parametrize("support", [True, False])
def test_standalone_modes(monkeypatch, tmp_path, ch, flag, support):
	monkeypatch.setattr(ch, "OFFSET_SUPPORT", support)
	h = Harness(monkeypatch, tmp_path, ch)
	_check(f"mode_{flag.strip('-')}_{'on' if support else 'off'}", h.run(flag, "--dry-run"))


def test_missing_library_path_exits(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, answers={"_other": [""]})
	_check("missing_path", h.run(library=str(tmp_path / "nope")))


def test_library_path_is_a_file_exits(monkeypatch, tmp_path, ch):
	h = Harness(monkeypatch, tmp_path, ch, answers={"_other": [""]})
	_check("path_is_file", h.run(library=str(h.lib / "not_a_folder.txt")))
