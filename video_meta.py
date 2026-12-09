"""Per-song video_meta.json: video-match confidence, edition flags, offset-detection results.

Split out of CH-VideoScript.py (SPEC-archify-fixes, COUP-a13720440dbf); CH-VideoScript.py
re-imports every name, so existing callers keep working.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path


VIDEO_METADATA_FILENAME = "video_meta.json"


def load_existing_video_confidence(song_folder: str) -> int | None:
    """Load the stored confidence for a previously downloaded video, if available."""
    metadata_path = Path(song_folder) / VIDEO_METADATA_FILENAME
    if not metadata_path.exists():
        return None

    try:
        with metadata_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        confidence = data.get("confidence")
        return int(confidence) if confidence is not None else None
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


#Real evidence (2026-07-14): "Weezer - My Name Is Jonas (2024 Remaster)" and
#"My Chemical Romance - Helena [Official Music Video - 4K Film Restored]" both
#produced offsets of 60-90% of the song's own length -- a remaster/restoration
#is very likely re-timed from the original release the chart's backing track
#was built against, which a simple linear time-shift can't reconcile. This
#doesn't fix the underlying cross-correlation limitation, but flags the risk
#before a confidently-wrong offset gets written.
_EDITION_MARKER_RE = re.compile(
    r"\b(remaster(?:ed)?|restored|extended(?:\s+edition)?|director'?s?\s*cut|"
    r"\d*\w*\s*anniversary\s*edition|special\s*edition|alternate\s*(?:version|cut|take)|"
    r"redux|reissue)\b",
    re.IGNORECASE,
)


def detect_edition_marker(title: str | None) -> str | None:
    """Return the matched edition-marker keyword (lowercased) if a video title
    suggests a different cut/timing than a plain official video, else None."""
    if not title:
        return None
    match = _EDITION_MARKER_RE.search(title)
    return match.group(1).lower() if match else None


def save_video_metadata(song_folder: str, confidence: int, url: str, title: str | None = None) -> None:
    """Persist metadata for the downloaded video so future runs can decide whether to replace it."""
    metadata_path = Path(song_folder) / VIDEO_METADATA_FILENAME
    #Merge into any existing file: other keys (offset, offset_v2, chart_rename_*) must survive.
    metadata: dict = {}
    if metadata_path.exists():
        try:
            loaded = json.loads(metadata_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                metadata = loaded
        except (OSError, ValueError):
            metadata = {}
    metadata["confidence"] = confidence
    metadata["url"] = url
    if title is not None:
        metadata["title"] = title
        edition_flag = detect_edition_marker(title)
        if edition_flag:
            metadata["edition_flag"] = edition_flag
        else:
            metadata.pop("edition_flag", None)  # stale flag from a previous video's title
    fd, tmp_path = tempfile.mkstemp(dir=song_folder, suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2)
        os.replace(tmp_path, metadata_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def load_edition_flag(song_folder: str) -> str | None:
    """Return the persisted edition-marker flag for a folder's downloaded video, if any."""
    metadata_path = Path(song_folder) / VIDEO_METADATA_FILENAME
    if not metadata_path.exists():
        return None
    try:
        with metadata_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data.get("edition_flag")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


#Real evidence (2026-07-14): three Test-library songs computed offsets of
#-145632ms/-306032ms/-153840ms against song lengths of 207619/338000/206600ms
#-- 60-90% of the song's own length -- with confidence scores (3.3-6.2) that
#otherwise clear the acceptance threshold. When video and song durations are
#close, a genuine sync offset should be a small fraction of the song length
#(a few seconds of intro/outro padding), not the majority of it.
MAX_PLAUSIBLE_OFFSET_FRACTION = 0.3


def is_offset_magnitude_plausible(offset_ms: int, song_length_ms: int | None) -> bool:
    """False if the offset's magnitude exceeds MAX_PLAUSIBLE_OFFSET_FRACTION of the song length.

    Never blocks when song_length_ms is missing/zero -- nothing to sanity-check
    against, so this guardrail simply doesn't apply rather than failing closed
    on incomplete data.
    """
    if not song_length_ms or song_length_ms <= 0:
        return True
    return abs(offset_ms) <= MAX_PLAUSIBLE_OFFSET_FRACTION * song_length_ms


#Offset statuses that represent a completed, meaningful attempt -- re-running against
#the same video/audio without any change would just recompute the same result, so
#these are skipped on rerun. "error" is deliberately excluded: it represents an
#unexpected failure (ffmpeg crash, transient I/O error, etc.) that may not recur,
#so it's always retried on the next run.
SETTLED_OFFSET_STATUSES = (
    "written", "low_confidence", "no_reference_audio", "vfr_exceeds_window",
    "implausible_magnitude", "edition_mismatch_risk",
)


def load_offset_metadata(song_folder: str) -> dict | None:
    """Load the stored offset-detection result for a song folder, if available."""
    metadata_path = Path(song_folder) / VIDEO_METADATA_FILENAME
    if not metadata_path.exists():
        return None
    try:
        with metadata_path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data.get("offset")
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return None


def is_offset_settled(song_folder: str) -> bool:
    """Return True if a prior offset attempt already reached a settled status."""
    offset_meta = load_offset_metadata(song_folder)
    if not offset_meta:
        return False
    return offset_meta.get("status") in SETTLED_OFFSET_STATUSES


def save_offset_metadata(song_folder: str, offset_ms: int, confidence: float, status: str, source: str = "computed") -> None:
    """Persist an offset-detection result into video_meta.json, merging with existing fields.

    Merges rather than overwrites so this never clobbers the video-match confidence/url
    save_video_metadata() already wrote for the same folder. source is "computed" (the
    audio-correlation path) or "spreadsheet" (a pre-vetted offset from the lookup sheet)
    -- both are settled once written, but the source is worth keeping for the library report.
    """
    metadata_path = Path(song_folder) / VIDEO_METADATA_FILENAME
    metadata: dict = {}
    if metadata_path.exists():
        try:
            with metadata_path.open("r", encoding="utf-8") as handle:
                metadata = json.load(handle)
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            metadata = {}

    metadata["offset"] = {
        "offset_ms": offset_ms,
        "confidence": confidence,
        "status": status,
        "source": source,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    #atomic write -- this file is also read by the video-match confidence logic, so a
    #half-written file from a crash mid-write would corrupt both concerns, not just this one.
    fd, tmp_path = tempfile.mkstemp(dir=song_folder, suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)
        os.replace(tmp_path, metadata_path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
