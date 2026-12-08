# Overnight report — video sync v2 (2026-12-05 → 12-06)

Branch `overnight/video-sync-2026-12-05` (local only: no push, PR or merge). Spec: `SPEC-video-sync.md`; audit: `AUDIT-video-sync.md`; progress log: `tasks/overnight-2026-12-05.md`.

## Headline
- **221 `video_start_time` values written** to the real library (117 where none/0 existed, 104 corrections), each verified by two independent methods; every written file was backed up first.
- **28 new videos downloaded** (screen + audio-fingerprint gated); 10 wrong candidates were rejected after staging. Download budget fully spent: 50/50 fetches (11 were wasted on HTTP 403 before I upgraded yt-dlp).
- **275 existing videos flagged for your review** (nothing removed, moved or replaced).
- **575 videos have no audio track and cannot be re-synced** by audio methods. Not guessed.

## VERIFIED (measured, with evidence)
**Tests:** 476 pass (`.venv/Scripts/python -m pytest`). The default `python` has numpy 2.5.1 which breaks the offset backend; use `.venv`.

**Offset algorithm (v2: multi-window onset-envelope consensus, <1 ms refinement, reference = sum of all stems)**
- Held-out synthetic set (songs not used for tuning): 97.6% of clean/codec/level/bandpass positives accepted, 100% of accepted within 50 ms (max 2 ms); 0 of 100 wrong-song negatives accepted; second method (1 kHz envelope) agreed on 100% of accepted.
- Real library: of 269 videos with audio, 201 accepted (77%), second method agreed on 201/201 (research/eval/offset_summary.md). Third method (chroma) agreed within 30 ms on 49/49 sampled (max gap 12.8 ms) and on 50/50 of the large-change rows (one errored).
- Sign convention: tested with ffmpeg-delayed pairs for every method (+3 s intro → +3000 ms).

**Real-library writes (run `apply-20261206`)**
- Changes vs old value among the 104 corrections: ≤20 ms: 0 (those are kept as "agrees"), 20–50: 19, 50–250: 33, 250–500: 6, **>500 ms: 46** (e.g. −26880 → +30968). 46 of the >500 corrections replaced old values that are multiples of 64 ms and not round hundreds — the signature of the old v1 algorithm, which only correlated the (often silent) `song.ogg`.
- Confidence of written rows: min 0.73, median 1.00, 214 of 221 ≥ 0.90; all 221 had method-B agreement.
- Not written: 24 agreed with the existing value (kept), 41 rejected (low confidence), 26 "review", 5 held (below), 3 had no reference audio.
- Spot check of 3 song.ini diffs: only the `video_start_time` line changed.
- **Backup/restore:** backup tree `M:\_ch_sync_backups\apply-20261206` (manifest 1106 entries). `restore_backup.py` dry-run over it: 550 files would be restored, 3 created files quarantined, 0 conflicts, 0 errors. A separate byte-identical round trip was also run on copies of 3 real song folders before any write.

**Wrong-video screen (metadata + duration tiers; held-out odd rows of 150 hand-labelled candidates)**
- Hard-reject precision 97.6% (target ≥95%) — met. False-reject on right videos 3.4% (1/29; target ≤2%) — **missed**, probably a channel named "…FC" tripping the standalone "fc" keyword; not fixed (untested on held-out data). Wrong videos rejected 87%; wrong videos still passing 6/46 — mitigated for new downloads by the fingerprint tier.
- Fingerprint tier (chromaprint): same song re-encoded/delayed → 0.85–0.93 similarity; different songs ≈0.0–0.54; thresholds 0.65/0.58. Added silence masking (not in the spec): without it, silent stretches matched at 0.98.

**Downloads (run `apply-20261206-dl2`)**
- 28 downloaded into folders that had no video (fp=match for most; 3 with fp=uncertain: e.g. Until I Feel Nothing, Another Way to Die), 37 folders had no passing candidate, 4 gave up after 2 rejected candidates, 10 rejected candidates staged in `.cache\staging\` (not in the library).
- Folders where a downloaded video got no offset because the offset check said reject/review: Don't Bring Me Down (ELO), Lie to My Face / Get Up Offa That Thing (review) — video present, no `video_start_time` written.
- Restore dry-run of this run: 53 restore, 56 created files quarantined, 0 conflicts.

## HOPED-FOR / NOT VERIFIED
- **No in-game playtest.** Nothing was loaded in Clone Hero. Offsets are correct as audio alignment, but CH's own video decoding, any engine latency, and sign convention were never confirmed in-game (Task 12/16/18 playtests still yours). Please playtest 3–4 of the 221 (suggested: the large corrections, e.g. Grammatrain – The Last Sound −5696 → −3444; Eurobeat Brony – Discord −26880 → +30968).
- The three offset methods share the same decoded reference audio; they are different features but not independent audio sources.
- The 104 "corrections" replace values that may have been playtested by a human. 58 were within 500 ms; 46 were >500 ms and mostly v1 signatures, but a few non-signature ones may be deliberate (see held list).
- Screen on existing videos works from metadata re-fetch (249 videos with a stored URL) and duration only; 410 existing videos got a `duration_only` verdict (no title known).
- Screen false-reject target missed (3.4% vs 2%, n=29 — small sample).
- The tuned thresholds come from one night of data; 150 labels is a small set.

## NOT DONE (and why)
- **575 silent videos** (no audio track) — cannot be audio-synced. Options: re-download them (they'd consume the YouTube cap) or accept manual sync.
- No existing video was removed/replaced/moved (policy). 275 flagged in `tasks/overnight-2026-12-05-existing-video-flags.csv`.
- 5 offset changes **held for your review** (large change to a value that looks hand-set): Amberian Dawn – Cold Kiss (4060), Dwight Yoakam – Intentional Heartache RB3 (−4800), Eric Cartman – Poker Face (−14400), Full-Source – It's Not You, It's Everyone (−3200), Rob Zombie – Life And Times Of A Teenage Rock God (111200). The computed value for each is in that folder's `video_meta.json` under `offset_v2.offset_ms`.
- `[dupN]`, `_needs_review`, `_duplicates_review` folders were skipped entirely.
- 11 of the 50 downloads were burned on 403 errors from the old yt-dlp (upgraded in `.venv` to 2026.12.06; 1 further fetch was a diagnostic).
- Scan found only 249 stored YouTube URLs among library videos (earlier estimate of 626 counted folders outside the scan).

## DECISIONS FOR YOU (with recommendations)
1. **Playtest** ~4 of the corrected songs (list above) before trusting the other ~220. Recommend: yes, before anything else.
2. **Review the 5 held offsets** — recommend accepting the computed values after a quick playtest, then re-running `tools/run_library.py --apply --phase resync` (the policy would need the hold relaxed for them).
3. **Existing-video flag list (275)** — recommend a quick skim of `likely_wrong` rows (144) first; I did not move anything.
4. **Silent videos (575)** — recommend deciding whether a later night should re-fetch audio-only for the ~90 with a stored URL (counts against the fetch cap).
5. **Fix the standalone "fc" keyword** in the screen (match whole-word in title only, not channel names) — recommend yes, then re-measure on fresh labels.
6. **Merge**: the branch holds 43 commits; nothing is merged or pushed. Recommend reviewing the diff in `CH-VideoScript.py` (5 small edits) and `sync_apply.py` before merging.

## How to restore
```powershell
# preview (default, changes nothing)
.venv\Scripts\python restore_backup.py "M:\_ch_sync_backups\apply-20261206"
# apply — restores song.ini / video_meta.json files exactly as they were
.venv\Scripts\python restore_backup.py "M:\_ch_sync_backups\apply-20261206" --apply
# download run: moves created videos/meta aside (quarantine), does not delete
.venv\Scripts\python restore_backup.py "M:\_ch_sync_backups\apply-20261206-dl2" --apply
```
Use `$env:PYTHONIOENCODING='utf-8'` if song names with non-ASCII characters print an encoding error. Use `--only GLOB` to restore a subset.

## Incidents
- An agent ran `rm -rf .cache` during test cleanup (gitignored scratch); rebuilt. Tests now isolated from `.cache/`, `backups/` and the real budget file (`tests/conftest.py`).
- First download attempt: 11 fetches burned on HTTP 403 (outdated yt-dlp), fixed by upgrading.
- Dry run planned downloads for all ~5,300 candidate folders (wasteful); stopped manually once resync + screen were done.

## Numbers at a glance
| item | count |
|---|---|
| library folders scanned (non-dup) | 8,014 (894 with a video) |
| videos with audio + reference audio | 269 (A accepted 201) |
| silent videos | 575 (incl. 12 in the apply run that also had no audio) |
| offsets written | 221 (117 new, 104 corrections: 19 ≤50 ms, 33 ≤250, 6 ≤500, 46 >500) |
| held for review / rejected / review / agreed | 5 / 41 / 26 / 24 |
| videos downloaded | 28 (+10 wrong candidates rejected after staging, 4 songs gave up) |
| existing videos flagged | 275 (144 likely_wrong, 131 suspect) |
| YouTube fetches | 50/50 (39 ok, 11 failed 403) |
