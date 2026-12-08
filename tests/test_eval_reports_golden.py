"""Golden output for the evaluation reports (SPEC-archify-fixes, COMP-7b2d0e46ad55, COMP-7afe40620cf3).

eval_offset.summarize() and eval_screen.render() turn the committed CSVs in research/eval/ into
markdown. Their refactor must produce byte-identical reports; the expected markdown was recorded
from the pre-refactor functions into tests/golden/eval_reports/.

Re-record only after an intended change: UPDATE_GOLDEN=1 pytest tests/test_eval_reports_golden.py
"""
import csv
import os
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
import eval_offset
import eval_screen
from video_screen import ScreenResult

EVAL = ROOT / "research" / "eval"
GOLDEN = Path(__file__).resolve().parent / "golden" / "eval_reports"


def _csv(name):
	with open(EVAL / name, encoding="utf-8", newline="") as fh:
		return list(csv.DictReader(fh))


def _check(name, text):
	path = GOLDEN / name
	if os.environ.get("UPDATE_GOLDEN") or not path.exists():
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail(f"golden file {name} was missing and has been written; re-run")
		return
	assert text == path.read_text(encoding="utf-8")


@pytest.mark.parametrize("which", ["both", "synth", "real", "none"])
def test_offset_summary(which):
	synth = _csv("offset_synth.csv") if which in ("both", "synth") else None
	real = _csv("offset_real.csv") if which in ("both", "real") else None
	_check(f"offset_summary_{which}.md", eval_offset.summarize(synth, real))


@pytest.mark.parametrize("split", ["all", "even", "odd"])
def test_screen_metrics_from_labels(tmp_path, split):
	out = tmp_path / "m.md"
	_check(f"screen_metrics_{split}.md",
	       eval_screen.main(["--labels", str(EVAL / "screen_labels.csv"), "--out", str(out), "--split", split]))


def test_screen_render_with_fingerprints_and_edge_cases():
	rows = [{"label": lab, "row_id": f"r{i}", "title": f"T{i}", "channel": f"C{i}"} for i, lab in
	        enumerate(["right", "right", "wrong_lyric", "wrong_other", "wrong_gameplay", "right"])]
	verdicts = ["reject", "pass", "pass", "suspect", "reject", "suspect"]
	fps = [{"verdict": "match"}, None, {"verdict": "different"}, {"verdict": "uncertain"}, None, {"verdict": "match"}]
	results = [(r, ScreenResult(v, 40 + 10 * i, [f"reason {i} (-{i})", "duration delta +3s suspect (-20)"],
	                            v == "reject", "hard" if i == 0 else "soft" if i == 5 else None), fp)
	           for i, (r, v, fp) in enumerate(zip(rows, verdicts, fps))]
	_check("screen_render_synthetic.md", eval_screen.render(results, Counter({"unsure": 2, "(blank)": 1})))
	_check("screen_render_empty.md", eval_screen.render([], Counter()))
