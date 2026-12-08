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
# Tier 2 hard bounds (s). T15: short side widened -25 -> -60; official music videos are often edits
# 25-45 s shorter than the album track (soft, then fingerprint), unrelated short videos are far shorter.
DUR_HARD_SHORT = -60
DUR_HARD_LONG = 150
DUR_HARD_RATIO = 2.5

HARD_KEYWORDS = [
	"lyric", "lyrics", "lyric video", "karaoke", "gameplay", "playthrough", "clone hero", "rock band",
	"guitar hero", "rocksmith", "yarg", "fortnite festival", "full combo", "fc", "100%", "expert+",
	"chart preview", "custom song", "reaction", "reacts", "tutorial", "lesson", "how to play",
	"guitar cover", "drum cover", "bass cover", "piano cover", "vocal cover", "tabs", "backing track",
	"no vocals", "instrumental", "nightcore", "slowed", "sped up", "reverb", "8d", "1 hour", "10 hours",
	"loop", "full album",
	# T15: rhythm-game shorthand seen in gameplay titles
	"rb1", "rb2", "rb3", "rb4", "rbn", "fbfc", "pro drums", "pro keys", "pro guitar",
]
# Matched in the title only: "FC" is also a football-club suffix in channel names
# ("Seattle Sounders FC" posted a right video; 2026-12-07 overnight follow-up).
TITLE_ONLY_KEYWORDS = {"fc"}
# "hard rock" is a genre (or the Hard Rock venue), not a difficulty (T15)
_DIFFICULTY_RE = re.compile(r"\b(?:expert|hard(?!\s+rock\b)|medium|easy|normal|beginner|advanced)(?:\+|\s+plus)?\b",
							re.IGNORECASE)
# Description: hard only for unambiguous game/karaoke mentions. A bare "rock band" is usually a genre
# ("an American rock band") and "rock band network" is artists promoting their RBN release (T15).
DESCRIPTION_KEYWORDS = ["clone hero", "guitar hero", "karaoke"]
_DESC_ROCK_BAND_GAME_RE = re.compile(r"(?<!\w)rock band (?:[1-4]|dlc|blitz|rivals|unplugged|vr)(?!\w)")
_DESC_ROCK_BAND_RE = re.compile(r"(?<!\w)rock band(?! network)(?!\w)")
DESC_ROCK_BAND_PENALTY = -15

# T15: a different performance/recording of the song (title only, hard unless owned). "live" next to
# "official (music) video" stays soft: such videos often lay the studio audio over live footage.
PERFORMANCE_KEYWORDS = ["live", "cover", "acoustic", "remix", "unplugged"]
LIVE_WITH_OFFICIAL_PENALTY = -25
_VENUE_RE = re.compile(r"\s@\s+\w")   # "Song @ Lollapalooza 2022" (fan-filmed live), not "@handle"

# (keyword, penalty, sets edition_flag)
SOFT_KEYWORDS = [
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
	if n and _has(normalize(t), normalize(n)):
		sim = 1.0   # T15: whole song name inside a longer "Artist - Song" title is a full name match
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
	if delta < DUR_HARD_SHORT or delta > DUR_HARD_LONG or video_dur > DUR_HARD_RATIO * song_dur:
		return "hard", delta
	if delta < -10 or delta > 45:
		return "soft", delta
	return "pass", delta


def _hard_reject_reasons(title, title_n, channel_n, desc_n, owned, own):
	"""Tier 1 hard rejects: game/lyric/cover keywords, difficulty terms, game mentions in the description.

	Returns (reasons, desc_rock_band_soft); any reason means a hard reject."""
	reasons = []
	for kw in HARD_KEYWORDS:
		k = normalize(kw)
		in_channel = kw not in TITLE_ONLY_KEYWORDS and _has(channel_n, k)
		if (_has(title_n, k) or in_channel) and not owned(kw):
			reasons.append(f"hard keyword: {kw}")
	for m in _DIFFICULTY_RE.finditer(title):
		word = normalize(m.group(0))
		if not any(_has(own, w) for w in word.split()):
			reasons.append(f"difficulty term: {m.group(0).strip()}")
	desc_reasons, desc_rock_band_soft = _description_reasons(desc_n, owned)
	return reasons + desc_reasons, desc_rock_band_soft


def _description_reasons(desc_n, owned):
	"""Unambiguous game/karaoke mentions in the description. Returns (hard reasons, rock_band_soft)."""
	reasons = [f"description mentions: {kw}" for kw in DESCRIPTION_KEYWORDS if _has(desc_n, kw) and not owned(kw)]
	if owned("rock band"):
		return reasons, False
	m = _DESC_ROCK_BAND_GAME_RE.search(desc_n)
	if m:
		return reasons + [f"description mentions: {m.group(0)}"], False
	return reasons, bool(_DESC_ROCK_BAND_RE.search(desc_n))


def _performance_reasons(title, title_n, official_video, owned):
	"""A different performance/recording (live, cover, remix...). Returns (hard reasons, live_soft)."""
	reasons, live_soft = [], False
	for kw in PERFORMANCE_KEYWORDS:
		if not _has(title_n, kw) or owned(kw):
			continue
		if kw == "cover" and _has(title_n, "cover art"):
			continue
		if kw == "live" and official_video:
			live_soft = True
			continue
		reasons.append(f"performance keyword: {kw}")
	if _VENUE_RE.search(title) and not owned("live"):
		reasons.append("performance keyword: @ venue")
	return reasons, live_soft


def _soft_penalties(title_n, owned):
	"""Title-only soft penalties, each at most once; "official audio" and "audio" not stacked.

	Returns (score change, reasons, edition_flag)."""
	delta, reasons, edition, audio_done = 0, [], False, False
	for kw, pen, ed in SOFT_KEYWORDS:
		is_audio = kw in ("official audio", "audio")
		if is_audio and audio_done:
			continue
		if _has(title_n, kw) and not owned(kw):
			audio_done = audio_done or is_audio
			delta += pen
			reasons.append(f"{kw} ({pen})")
			edition = edition or ed
	return delta, reasons, edition


def _channel_bonuses(candidate, channel, channel_n, artist_n, official_video):
	"""Channel trust and official-video bonuses. Returns (score change, reasons)."""
	delta, reasons = 0, []
	chan_core = re.sub(r"\b(?:vevo|official)\b", " ", channel_n)
	chan_core = re.sub(r"\s+", " ", chan_core).strip()
	if artist_n and chan_core and SequenceMatcher(None, chan_core, artist_n).ratio() >= 0.85:
		delta += 20
		reasons.append("channel matches artist (+20)")
	if channel_n.replace(" ", "").endswith("vevo"):
		delta += 20
		reasons.append("VEVO channel (+20)")
	if candidate.get("channel_is_verified"):
		delta += 10
		reasons.append("verified channel (+10)")
	if re.search(r"-\s*topic\s*$", channel.casefold()):
		delta -= 15
		reasons.append("Topic channel (-15)")
	if official_video:
		delta += 20
		reasons.append("official video (+20)")
	return delta, reasons


def _verdict(hard, check, score):
	if hard:
		return "reject"
	if check == "soft" or score < PASS_SCORE:
		return "suspect"
	return "pass"


def screen_metadata(candidate, song_info) -> ScreenResult:
	title = candidate.get("title") or ""
	channel = candidate.get("channel") or ""
	title_n, channel_n = normalize(title), normalize(channel)
	desc_n = normalize(candidate.get("description") or "")
	own = _own_text(song_info)

	def owned(kw):
		return _has(own, normalize(kw))

	official_video = _has(title_n, "official video") or _has(title_n, "official music video")
	hard_reasons, desc_rock_band_soft = _hard_reject_reasons(title, title_n, channel_n, desc_n, owned, own)
	perf_reasons, live_soft = _performance_reasons(title, title_n, official_video, owned)
	reasons = hard_reasons + perf_reasons
	hard = bool(reasons)

	score = _base_score(title, song_info.get("artist"), song_info.get("name"))
	if live_soft:
		score += LIVE_WITH_OFFICIAL_PENALTY
		reasons.append(f"live with official video ({LIVE_WITH_OFFICIAL_PENALTY})")
	if desc_rock_band_soft:
		score += DESC_ROCK_BAND_PENALTY
		reasons.append(f"description mentions rock band ({DESC_ROCK_BAND_PENALTY})")
	soft_delta, soft_reasons, edition = _soft_penalties(title_n, owned)
	bonus, bonus_reasons = _channel_bonuses(candidate, channel, channel_n, normalize(song_info.get("artist")),
	                                        official_video)
	score += soft_delta + bonus
	reasons += soft_reasons + bonus_reasons

	# tier 2
	check, delta = screen_duration(candidate.get("duration"), _song_dur_s(song_info))
	if check == "hard":
		hard = True
		reasons.append(f"duration delta {delta:+.0f}s out of range")
	elif check == "soft":
		score -= 20
		reasons.append(f"duration delta {delta:+.0f}s suspect (-20)")

	score = max(0, min(100, score))
	return ScreenResult(_verdict(hard, check, score), score, reasons, hard, check, edition)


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

import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import run_cache

FP_ITEM_S = 0.1238
FP_MATCH = 0.65
FP_UNCERTAIN = 0.58
FP_MIN_OVERLAP = 240
FP_MIN_OVERLAP_SHORT = 120
FP_ALGO = "fpcalc-raw-v1"

_POP8 = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


def _run_fpcalc(path, length):
    r = subprocess.run(
        ["fpcalc", "-raw", "-json", "-length", str(int(length)), str(path)],
        capture_output=True, text=True, timeout=300,
    )
    if r.returncode != 0:
        raise RuntimeError(f"fpcalc failed: {r.stderr.strip()[:200]}")
    import json
    fp = json.loads(r.stdout).get("fingerprint")
    if not fp:
        raise RuntimeError("fpcalc returned no fingerprint")
    return [int(x) & 0xFFFFFFFF for x in fp]


def fingerprint_file(path, cache=None, length=600):
    """Raw chromaprint ints for the first ``length`` s of audio in ``path`` (audio or video).

    Cached per (abs path, mtime, size, length) via run_cache.file_key. Falls back to an
    ffmpeg-decoded wav when fpcalc cannot read the file directly.
    """
    key = run_cache.file_key(path) + f"-{int(length)}-{FP_ALGO}"
    cp = cache.fp_path(key) if cache is not None else None
    if cp is not None:
        hit = run_cache.read_json(cp)
        if hit and "fp" in hit:
            return hit["fp"]
    try:
        fp = _run_fpcalc(path, length)
    except (RuntimeError, ValueError):
        ff = shutil.which("ffmpeg")
        if not ff:
            raise
        with tempfile.TemporaryDirectory() as td:
            wav = Path(td) / "a.wav"
            subprocess.run(
                [ff, "-v", "error", "-y", "-i", str(path), "-vn", "-ac", "1", "-ar", "11025",
                 "-t", str(int(length)), str(wav)],
                check=True, capture_output=True, timeout=600,
            )
            fp = _run_fpcalc(wav, length)
    if cp is not None:
        run_cache.atomic_write_json(cp, {"fp": fp})
    return fp


def _popcount32(a):
    a = a.astype("<u4", copy=False)
    return _POP8[a.view(np.uint8)].reshape(-1, 4).sum(axis=1, dtype=np.int64)


FP_DEAD_RUN = 16  # >= this many identical consecutive items (~2 s) = silence/constant, ignored


def _live_mask(a):
    """False where an item sits in a run of >= FP_DEAD_RUN identical values (silence)."""
    n = len(a)
    live = np.ones(n, dtype=bool)
    if n == 0:
        return live
    change = np.flatnonzero(np.diff(a.astype(np.int64)) != 0) + 1
    starts = np.concatenate(([0], change))
    ends = np.concatenate((change, [n]))
    for st, en in zip(starts, ends):
        if en - st >= FP_DEAD_RUN:
            live[st:en] = False
    return live


def fingerprint_similarity(song_fp, video_fp, min_lag_s=-30.0, max_lag_s=30.0, min_overlap=None):
    """(sim, k*) = best 1 - BER over shifts k, video index = song index + k.

    Silent/constant stretches (either side) are excluded from the overlap count, since two
    silences would otherwise "match". Returns (0.0, None) when no shift has enough overlap.
    """
    s = np.asarray(song_fp, dtype=np.uint32)
    v = np.asarray(video_fp, dtype=np.uint32)
    ls, lv = _live_mask(s), _live_mask(v)
    if min_overlap is None:
        min_overlap = FP_MIN_OVERLAP if min(len(s), len(v)) >= 2 * FP_MIN_OVERLAP else FP_MIN_OVERLAP_SHORT
    if min_overlap <= 0:
        return 0.0, None
    k_lo = int(math.floor(min_lag_s / FP_ITEM_S))
    k_hi = int(math.ceil(max_lag_s / FP_ITEM_S))
    best, best_k = 1.0, None
    for k in range(k_lo, k_hi + 1):
        i0 = max(0, -k)
        i1 = min(len(s), len(v) - k)
        if i1 - i0 < min_overlap:
            continue
        m = ls[i0:i1] & lv[i0 + k:i1 + k]
        n = int(m.sum())
        if n < min_overlap:
            continue
        bits = _popcount32(s[i0:i1] ^ v[i0 + k:i1 + k])[m].sum()
        ber = bits / (32.0 * n)
        if ber < best:
            best, best_k = ber, k
    if best_k is None:
        return 0.0, None
    return 1.0 - best, best_k


def fingerprint_verdict(sim):
    if sim >= FP_MATCH:
        return "match"
    if sim >= FP_UNCERTAIN:
        return "uncertain"
    return "different"


def compare_audio_fingerprint(song_path, video_path, cache=None, song_dur=None, video_dur=None):
    """Tier 3: dict(sim, k, lag_s, verdict). Lag range per SPEC A4."""
    sd = song_dur or 0
    vd = video_dur or 0
    length = math.ceil(max(sd, vd)) + 1 if (sd or vd) else 600
    sfp = fingerprint_file(song_path, cache, length)
    vfp = fingerprint_file(video_path, cache, length)
    max_lag = max(30.0, (vd - sd) + 30.0) if (sd and vd) else 30.0
    sim, k = fingerprint_similarity(sfp, vfp, -30.0, max_lag)
    return {"sim": sim, "k": k, "lag_s": None if k is None else k * FP_ITEM_S,
            "verdict": fingerprint_verdict(sim)}
