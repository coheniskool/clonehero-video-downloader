# AUDIT — download → offset → write pipeline (2026-12-05)

Read-only audit. Evidence: code read of `CH-VideoScript.py` / `clonehero_video_offset.py`, `pytest`, a library-wide inventory (`tools/library_scan.py`, 894 folders with a video, `[dup]`/review folders excluded), and a 20-song real measurement (`tools/audit_measure.py` → `research/audit/audit_measure.csv`, 15 measurable).

## Test suite
- Default `python` (3.14, user-site numpy **2.5.1**): `263 passed, 2 failed` — both sign-convention tests fail with `Numba needs NumPy 2.4 or less`.
- Project `.venv` (numpy pinned 2.3.5, system-site-packages): **265 passed**. Use `.venv/Scripts/python` for everything.

## Findings, ranked by impact

1. **63% of library videos have no audio stream (563 of 894), so audio correlation cannot run on them.** Only 269 videos have both a video audio track and a `song.*` reference. 365 of the silent ones have no stored URL (came from outside this tool). Re-syncing silent videos needs a re-download (audio) or a different, weaker method. Today these produce `status: error` (ffmpeg extract fails) and are retried forever.
2. **Existing videos are never re-synced.** `apply_audio_offset()` runs only immediately after a fresh download in `main()`. 705 songs carry a hand-set `video_start_time` (205 are multiples of 1000 ms, 269 multiples of 100 ms, i.e. human nudges) and nothing ever re-checks them.
3. **A new offset overwrites an existing `video_start_time` unconditionally** (`patch_song_ini`), with no comparison to the old value, no confidence gate relative to it, and no backup of the ini.
4. **Silent breakage of the backend in the default environment.** With numpy 2.5.x every `compute_offset` returns `status: error, offset 0`; the run carries on, prints "Skipping offset detection: error", writes nothing. (Fixed for tonight by `.venv`; `pip-install.txt` pins it but nothing enforces it at import time.)
5. **Video choice is weak.** `search_youtube_candidates` takes `ytsearch3`, discards channel/duration/description (yt-dlp flat results *do* provide `channel`, `channel_is_verified`, `duration`, `view_count`, snippet `description` at no extra cost), and ranks only by `SequenceMatcher(song title, whole video title)` + "official" bonus. No rejection of lyric / lyrics / karaoke / gameplay / playthrough / Clone Hero / Rock Band / Guitar Hero / reaction / FC / 100%; only the difficulty regex. No duration-vs-`song_length` check, though `song_length` is in every ini. Stored confidences for the 626 videos that have one: mean 61, only 9 are ≥ 80, none ≥ 90 — the score barely separates right from wrong. No title is stored for existing videos, so they cannot be screened offline; the stored URL (626) allows a metadata-only re-fetch.
6. **Cheap duration evidence says many videos are not the same cut.** Video-vs-song duration: median |Δ| 4.9 s, but 287/766 differ by > 10 s, 98 by > 30 s, 37 by > 60 s. Some are legitimate (intro/outro footage), some are wrong videos. Nothing consults this today.
7. **Offset algorithm is a coarse, single-window, uncalibrated.** `audio_offset_finder.find_offset_between_files`: MFCC (26 coeff) at 8 kHz, hop 128 ⇒ **16 ms quantization** (computed values land on multiples of 16 ms, e.g. 8768, 304, −4336); correlates one window of ≤ 2000 frames (~32 s) taken from the *start* of the video against the song, so a video with a long intro, a cold-open, or a mid-song edit gets one vote from one place; unnormalised sum-product, so loud passages dominate. Output "confidence" is the z-score of the peak: measured 2.9–27.4 on real songs, while `MIN_STANDARD_SCORE = 0.5` accepts essentially everything (its own comment says it was never recalibrated). Recorded real failures: score 2.94 gave −152592 ms (song is 263 s) — only the `0.3 × song_length` magnitude guard stops it.
8. **Computed vs existing offsets disagree by 50–150 ms on most songs** (sample of 15: 4 within 50 ms, 7 within 50–250 ms, 4 > 250 ms; large ones: Color Theory −132944, Free Spirit +6128, Metallica M.o.P. 1000, Taylor Swift −308). Existing values are human-rounded, so the truth is unknown until a second method adjudicates (Step 4 of the run). Sign convention itself is tested and matches (`-time_offset`).
9. **`reencode_to_cfr` does not choose a codec**: `ffmpeg -i video.webm -r 30 out.webm` defaults to **VP9**, which this Clone Hero build cannot decode (`Unsupported video codec 'VP9'`, documented in `download_video_if_needed`). It also re-encodes in place with no backup and `probe_frame_rate` flags VFR whenever `r_frame_rate != avg_frame_rate` as strings (e.g. `30/1` vs `30000/1001`-style mismatches), so the lossy rewrite can fire on files that are effectively CFR. Library has 91 `video.webm` (VP8) that would be damaged by this path. Tonight's run must never re-encode.
10. **Edition-marker guard only fires on freshly downloaded titles** (`edition_flag` from `video_meta.json`), which existing videos lack.
11. **`error`/`no_audio` outcomes are not distinguished**; `no_reference_audio` is persisted but a silent video is "error" and retried every run (minor).
12. Minor: `save_video_metadata` overwrites `video_meta.json` wholesale (drops `chart_rename_*` keys and the offset record that `save_offset_metadata` wrote — order-dependent); `[dupN]` folders are not excluded by the main loop.

## What fails silently
- Backend errors → "error" with `offset_ms = 0` (finding 4); silent videos → "error" (1, 11); wrong-song matches only caught if the magnitude guard happens to trip (7); VP9 re-encode (9); metadata overwrite (12).

## Implications for the spec
- Audio-based correlation covers at most 269 existing videos + new downloads; silent videos must be *reported*, not guessed.
- Accuracy work: sub-frame (≤ 2 ms) refinement, multi-window consensus, normalised features, calibrated confidence, never lower-confidence-overwrite.
- Wrong-video screen must run on metadata first (free), on duration second (free), on audio fingerprint third (only when audio exists).
