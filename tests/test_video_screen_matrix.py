"""Equivalence matrix for video_screen.screen_metadata() (SPEC-archify-fixes, COMP-4d8b31dc73d6).

Inputs: the 150 real candidates in research/eval/screen_candidates.csv, plus a synthetic grid that
hits every keyword list, ownership exemption, channel bonus/penalty, description rule and duration
band. Each ScreenResult (verdict, score, reasons, flags) is hashed; the hashes were recorded from the
pre-refactor function into tests/golden/video_screen_matrix.json.

Re-record only after an intended change: UPDATE_GOLDEN=1 pytest tests/test_video_screen_matrix.py
"""
import csv
import hashlib
import itertools
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import video_screen as vs

GOLDEN = Path(__file__).resolve().parent / "golden" / "video_screen_matrix.json"

TITLE_BITS = (
	[kw for kw in vs.HARD_KEYWORDS] + vs.PERFORMANCE_KEYWORDS + [kw for kw, _, _ in vs.SOFT_KEYWORDS]
	+ ["expert", "Expert+", "hard", "hard rock", "medium plus", "official video", "official music video",
	   "(mv)", "music video", "@ Lollapalooza", "cover art", "official audio + audio", "live official video", ""]
)
CHANNELS = ["", "The Band", "TheBandVEVO", "The Band - Topic", "Seattle Sounders FC", "Clone Hero Charts",
            "Official The Band"]
DESCRIPTIONS = ["", "karaoke version", "Rock Band 3 DLC", "an American rock band", "rock band network release",
                "guitar hero"]
DURATIONS = [None, 200, 170, 135, 240, 360, 600]
SONGS = [
	{"name": "Song", "artist": "The Band", "song_length": "200000"},
	{"name": "Live Forever (Acoustic)", "artist": "The Band", "album": "Rock Band Hits", "song_dur_s": 200},
	{"name": "Song", "artist": "", "folder": r"F:\Songs\Lyric Karaoke Remix"},
]


def _synthetic():
	for i, (bit, song) in enumerate(itertools.product(TITLE_BITS, SONGS)):
		title = f"The Band - {song['name']} ({bit})" if bit else f"The Band - {song['name']}"
		chan = CHANNELS[i % len(CHANNELS)]
		desc = DESCRIPTIONS[i % len(DESCRIPTIONS)]
		dur = DURATIONS[i % len(DURATIONS)]
		yield f"t/{i}", {"title": title, "channel": chan, "description": desc, "duration": dur,
		                 "channel_is_verified": i % 3 == 0}, song
	for i, (chan, desc, dur, ver) in enumerate(itertools.product(CHANNELS, DESCRIPTIONS, DURATIONS, (False, True))):
		yield f"c/{i}", {"title": "The Band - Song (Official Video)", "channel": chan, "description": desc,
		                 "duration": dur, "channel_is_verified": ver}, SONGS[0]


def _real():
	with open(ROOT / "research" / "eval" / "screen_candidates.csv", encoding="utf-8", newline="") as fh:
		for row in csv.DictReader(fh):
			cand = {"title": row["title"], "channel": row["channel"], "description": row["description"],
			        "duration": float(row["duration"]) if row["duration"] else None}
			song = {"name": row["name"], "artist": row["artist"], "folder": row["folder"],
			        "song_length": row["song_length"]}
			yield f"r/{row['row_id']}", cand, song


def _digest(res):
	blob = json.dumps([res.verdict, res.score, res.reasons, res.hard_reject, res.duration_check, res.edition_flag])
	return hashlib.sha1(blob.encode()).hexdigest()[:16]


def test_screen_metadata_matrix():
	actual = {key: _digest(vs.screen_metadata(c, s)) for key, c, s in itertools.chain(_real(), _synthetic())}
	assert len(actual) > 900
	if os.environ.get("UPDATE_GOLDEN") or not GOLDEN.exists():
		GOLDEN.write_text(json.dumps(actual, indent=0, sort_keys=True), encoding="utf-8")
		if not os.environ.get("UPDATE_GOLDEN"):
			pytest.fail("golden file was missing and has been written; re-run")
		return
	expected = json.loads(GOLDEN.read_text(encoding="utf-8"))
	assert sorted(actual) == sorted(expected)
	changed = [k for k in expected if actual[k] != expected[k]]
	assert not changed, f"{len(changed)} results changed, e.g. {changed[:5]}"
