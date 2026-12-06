"""Wrong-video screen (SPEC-video-sync.md B1-B2; tier 3 is added at the end of this file).

Tier 1: metadata keywords, channel trust, view-count tiebreak.
Tier 2: video duration vs song length.

candidate: dict with title, channel, channel_is_verified, duration (s), view_count, description.
song_info: dict with name, artist, album, folder, and song_length (ms, as in song.ini)
           or song_dur_s (seconds).
"""

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

PASS_SCORE = 70
TIE_WINDOW = 5

HARD_KEYWORDS = [
	"lyric", "lyrics", "lyric video", "karaoke", "gameplay", "playthrough", "clone hero", "rock band",
	"guitar hero", "rocksmith", "yarg", "fortnite festival", "full combo", "fc", "100%", "expert+",
	"chart preview", "custom song", "reaction", "reacts", "tutorial", "lesson", "how to play",
	"guitar cover", "drum cover", "bass cover", "piano cover", "vocal cover", "tabs", "backing track",
	"no vocals", "instrumental", "nightcore", "slowed", "sped up", "reverb", "8d", "1 hour", "10 hours",
	"loop", "full album",
]
_DIFFICULTY_RE = re.compile(r"\b(?:expert|hard|medium|easy|normal|beginner|advanced)(?:\+|\s+plus)?\b",
							re.IGNORECASE)
DESCRIPTION_KEYWORDS = ["clone hero", "rock band", "guitar hero", "karaoke"]

# (keyword, penalty, sets edition_flag)
SOFT_KEYWORDS = [
	("live", -25, False), ("cover", -30, False), ("acoustic", -25, False), ("remix", -25, False),
	("official audio", -15, False), ("audio", -15, False), ("visualizer", -20, False),
	("demo", -15, False), ("extended", -15, False), ("radio edit", -10, False),
	("remaster", -10, True), ("remastered", -10, True), ("4k", -10, True), ("restored", -10, True),
	("anniversary", -10, True),
]


@dataclass
class ScreenResult:
	verdict: str                 # "reject" | "suspect" | "pass"
	score: int
	reasons: list = field(default_factory=list)
	hard_reject: bool = False
	duration_check: str | None = None   # "pass" | "soft" | "hard" | None (unknown)
	edition_flag: bool = False


def normalize(text):
	"""Casefold, punctuation to space, whitespace collapsed. '%' and '+' survive as tokens."""
	text = (text or "").casefold().replace("%", "pct ").replace("+", "plus ")
	text = re.sub(r"[^\w\s]|_", " ", text)
	return re.sub(r"\s+", " ", text).strip()


def _has(norm_text, keyword):
	"""Whole-word / phrase match of an (already normalized) keyword."""
	return re.search(r"(?<!\w)" + re.escape(keyword) + r"(?!\w)", norm_text) is not None


def _own_text(song_info):
	parts = [song_info.get(k) or "" for k in ("name", "artist", "album", "folder")]
	return normalize(" ".join(parts))


def _song_dur_s(song_info):
	if song_info.get("song_dur_s"):
		return float(song_info["song_dur_s"])
	if song_info.get("song_length"):
		return float(song_info["song_length"]) / 1000.0
	return None


def _base_score(title, artist, name):
	"""Port of calculate_confidence() minus its cover/live/remix penalties (handled as soft penalties)."""
	t, n, a = title.lower(), (name or "").lower(), (artist or "").lower()
	score = 0
	if a and a in t:
		score += 30
	sim = SequenceMatcher(None, n, t).ratio()
	score += 40 if sim > 0.8 else 25 if sim > 0.6 else 15 if sim > 0.4 else 0
	if "official" in t:
		score += 20
	if "music video" in t or "(mv)" in t:
		score += 10
	return max(0, min(100, score))


def screen_duration(video_dur, song_dur):
	"""B2. Returns (check, delta_s); check is pass/soft/hard, or None when either duration is unknown."""
	if not video_dur or not song_dur:
		return None, None
	delta = video_dur - song_dur
	if delta < -25 or delta > 150 or video_dur > 2.5 * song_dur:
		return "hard", delta
	if delta < -10 or delta > 45:
		return "soft", delta
	return "pass", delta


def screen_metadata(candidate, song_info) -> ScreenResult:
	title = candidate.get("title") or ""
	channel = candidate.get("channel") or ""
	title_n, channel_n = normalize(title), normalize(channel)
	desc_n = normalize(candidate.get("description") or "")
	own = _own_text(song_info)
	artist_n = normalize(song_info.get("artist"))
	reasons, hard, edition = [], False, False

	def owned(kw):
		return _has(own, normalize(kw))

	# tier 1 hard rejects (title or channel)
	for kw in HARD_KEYWORDS:
		k = normalize(kw)
		if (_has(title_n, k) or _has(channel_n, k)) and not owned(kw):
			hard = True
			reasons.append(f"hard keyword: {kw}")
	for m in _DIFFICULTY_RE.finditer(title):
		word = normalize(m.group(0))
		if not any(_has(own, w) for w in word.split()):
			hard = True
			reasons.append(f"difficulty term: {m.group(0).strip()}")
	for kw in DESCRIPTION_KEYWORDS:
		if _has(desc_n, kw) and not owned(kw):
			hard = True
			reasons.append(f"description mentions: {kw}")

	score = _base_score(title, song_info.get("artist"), song_info.get("name"))

	# soft penalties (title only, each at most once; "official audio" and "audio" not stacked)
	audio_done = False
	for kw, pen, ed in SOFT_KEYWORDS:
		if kw in ("official audio", "audio"):
			if audio_done:
				continue
		if _has(title_n, kw) and not owned(kw):
			if kw in ("official audio", "audio"):
				audio_done = True
			score += pen
			reasons.append(f"{kw} ({pen})")
			edition = edition or ed

	# bonuses
	chan_core = re.sub(r"\b(?:vevo|official)\b", " ", channel_n)
	chan_core = re.sub(r"\s+", " ", chan_core).strip()
	if artist_n and chan_core and SequenceMatcher(None, chan_core, artist_n).ratio() >= 0.85:
		score += 20
		reasons.append("channel matches artist (+20)")
	if channel_n.replace(" ", "").endswith("vevo"):
		score += 20
		reasons.append("VEVO channel (+20)")
	if candidate.get("channel_is_verified"):
		score += 10
		reasons.append("verified channel (+10)")
	if re.search(r"-\s*topic\s*$", channel.casefold()):
		score -= 15
		reasons.append("Topic channel (-15)")
	if _has(title_n, "official video") or _has(title_n, "official music video"):
		score += 20
		reasons.append("official video (+20)")

	# tier 2
	check, delta = screen_duration(candidate.get("duration"), _song_dur_s(song_info))
	if check == "hard":
		hard = True
		reasons.append(f"duration delta {delta:+.0f}s out of range")
	elif check == "soft":
		score -= 20
		reasons.append(f"duration delta {delta:+.0f}s suspect (-20)")

	score = max(0, min(100, score))
	if hard:
		verdict = "reject"
	elif check == "soft" or score < PASS_SCORE:
		verdict = "suspect"
	else:
		verdict = "pass"
	return ScreenResult(verdict, score, reasons, hard, check, edition)


def rank_candidates(candidates, song_info, drop_rejected=True):
	"""Score all candidates; return [(candidate, ScreenResult)] best first.

	Score descending; candidates within 5 points of a bucket's top score are ordered by view_count.
	"""
	scored = [(c, screen_metadata(c, song_info)) for c in candidates]
	if drop_rejected:
		scored = [p for p in scored if p[1].verdict != "reject"]
	scored.sort(key=lambda p: -p[1].score)
	ranked, i = [], 0
	while i < len(scored):
		top = scored[i][1].score
		j = i
		while j < len(scored) and top - scored[j][1].score <= TIE_WINDOW:
			j += 1
		bucket = sorted(scored[i:j], key=lambda p: -(p[0].get("view_count") or 0))
		ranked.extend(bucket)
		i = j
	return ranked


# --- tier 3 ---
# Reserved for the audio-fingerprint tier (SPEC B3). Add it below this line; keep tier 1-2 code above.
