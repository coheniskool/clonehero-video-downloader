# Overnight run 2026-12-05 — progress file (re-read this on resume)

Branch: `overnight/video-sync-2026-12-05` (no push/PR/merge). Venv: `.venv` (python = `.venv/Scripts/python`; numpy pinned 2.3.5 — default `python` has numpy 2.5.1 in user-site which breaks numba/audio-offset-finder).

## Aaron's answers (do not re-ask)
1. Real writes to FULL library allowed; back up every song.ini (and any replaced file) to dated backup tree + manifest + tested restore script.
2. YouTube downloads capped at 50 total tonight (yt-dlp; cookies in untracked local_config.py).
3. Most common problem: WRONG START OFFSET; second: WRONG VIDEO (lyric video / gameplay). Screen by title/description.
4. Git: new branch, one commit per task, pip into project env OK, NO push/PR/merge. Never delete library files (move to review folder).
Library roots: F:\Clone Hero\Library\Songs (146 songs), M:\_Organized\Songs (7949; 947 with video; ~727 have video_start_time), M:\_Organized\Test (12).
Skip `[dupN]`, `_needs_review`, `_duplicates_review`.

## Log
- [x] Step 0: prior-work check (no other branches; nothing in F:/M:/temp relevant); branch created; housekeeping commit 3008601.
- Env finding: default python numpy 2.5.1 => 2 sign tests fail ("error"). In .venv: 265 pass.
- [ ] Step 1 audit  (in progress)
- [ ] Step 2 spec/plan
- [ ] Step 3 build
- [ ] Step 4 cross-check
- [ ] Step 5 full run
- [ ] Step 6 report
