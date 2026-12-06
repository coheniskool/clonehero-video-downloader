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
- [x] Step 1 audit: AUDIT-video-sync.md committed
- [ ] Step 2 spec/plan
- [ ] Step 3 build
- [ ] Step 4 cross-check
- [ ] Step 5 full run
- [ ] Step 6 report

## Status @ audit stage
- Running in background: `tools/audit_measure.py` (Sonnet agent a2cbe0e32db5f057e) -> research/audit/audit_measure*.{csv,md}; `tools/library_scan.py` -> .cache/library_scan.json (inventory of videos/durations).
- Code-read findings so far: find_offset_between_files uses MFCC xcorr, hop 128 @8kHz => 16ms quantization; correlates only first ~32s (2000 frames) of the video against song; no sub-frame refinement; no multi-window consensus; existing-video offsets are never recomputed (apply_audio_offset only after fresh download); new offset overwrites existing ini value unconditionally; search = ytsearch3 flat, ranks by title SequenceMatcher only, ignores channel/duration/description (yt-dlp flat results DO include channel, duration, verified flag, description snippet); only 626/946 existing videos have URL in video_meta.json, none store title.

## 2026-12-05 ~17:50 — Aaron: "this work should be in the overnight queue"
Decision: long jobs (T6,T7,T12,T18,T19) go through nightq (~/Projects/nightq; task scheduled daily 23:17, until 06:45). Dev + unit tests run directly. Step 2 done: SPEC-video-sync.md (Opus, 20 tasks), plan-video-sync.md, todo-video-sync.md. Step 3 in progress: next = dispatch parallel Sonnet tasks T2,T3,T4,T5,T6,T9,T10,T12 (non-overlapping files).
- 2026-12-05 ~18:10 committed T2,T3,T9,T10 (reviewed: tests green). Waiting on T4/T5 agent (a96a...), T6/T12 agent (a58c...). Next: T11 (fpcalc tier3) after T3, T13 label, then nightq jobs.
- ~18:25 T6,T12,T11 committed. nightq jobs queued: 1205-c194 (T6 synth), 1205-5606 (T12 refetch; scan has 249 URL folders not 626). T11 added silence-masking beyond B3 (flag in report). Waiting on T4/T5 agent a96a29570655336dc.
- ~19:00 T7 tool, T16 committed (438 tests). INCIDENT: a Sonnet agent ran rm -rf .cache (lost library_scan/synth/audit wavs; regenerated scan; synth rebuilds via nightq 1205-c194). Fixed: conftest isolates budget/cache from tests. Next: T17 run_library.py, queue T7 full run, T13 labels after refetch, T8/T15 Opus tuning.

## Supervisor rules (2026-12-05, from the Opus supervisor session)
1. Library-run backup tree goes OUTSIDE .cache and repo: `M:\_ch_sync_backups\<run_id>`; run refuses to start if backup root is inside .cache.
2. Every subagent: no rm/clean of any dir except temp dirs it created itself; never touch backup roots or library folders.
3. Before the full-library apply: restore_backup.py round trip verified on 3 real song folders (copies), recorded in the report.
- 17:56 T17 committed (448 tests). restore round-trip on 3 real folders (copies): byte-identical True, real untouched True (Clocks, Viva la Vida, Evanescence). Started nightq queue manually early: `nightq run --until 23:00` (c194 synth -> 5606 refetch -> 1331 eval). Next: when eval done -> T8 Opus calibrate; T13 labels; T14/T15; then dry run T18.
- T13/T14 tools committed; nightq job chv-t13-screen-harvest queued after refetch. Wait for queue (bvtsj025q) notification.
- Wake mechanism: background `nightq run` task (bvtsj025q) + Monitor until-loop on `nightq list` for jobs 1205-c194/5606/1331/3d44 (re-arm at 30m expiry). On resume: check nightq list, then T8 Opus calibration, T13 labelling, T14/T15, T18 dry run, T19 apply (only after reviewing diff + round trip already verified), T20 report.
- 23:30 nightq jobs all DONE (synth, refetch 249, eval, harvest). Eval: method A ok on 0/580 synth positives (accept@0.70 only 22), p95 errors huge => needs T8 Opus calibration/diagnosis. CronCreate fallback */37 set. Next: T8 (Opus), T13 blind labelling (screen_candidates.csv), T14, T15, T18, T19, T20.

## ACCEPTANCE BAR for writing offsets (written 2026-12-05 ~23:40, BEFORE the T8 result; from supervisor)
- Tune on one synthetic split, report on a held-out split (split by SONG, e.g. tune = songs with even index in truth.csv, held-out = odd). Do not tune on held-out.
- Held-out synthetic (clean/codec/level/bandpass classes): >=90% of ACCEPTED offsets within +-50 ms; accept rate usable (>=60% of those positives); 0 negatives accepted.
- Real songs: on accepted cases, method A agrees with the independent envelope cross-check (B, <=30 ms) on most (>=80%) of them; accepted count must be non-trivial (a 0% accept rate is NOT a pass).
- Deadline ~05:00: if the bar is not met, NO offsets are written to the library. Run dry-run only; report offset as BLOCKED with numbers. Screen/metadata work may still apply if its own eval (T14) holds up.
- 23:50 T13 labels (150) done, T14 baseline: hard-reject precision 93.8% (target 95), false-reject on right 8.8% (target <=2), recall wrong 80.6%. T15 Opus tuning dispatched (tune even row_ids, report odd). T8 Opus still running (a592dde63203d1af6).
- 00:05 T15 committed: held-out precision 97.6%, false-reject on right 3.4% (1/29, likely 'FC' in channel 'Seattle Sounders FC'; target 2% missed by one row), wrong-rejected 87%, wrong passing 6/46 (fingerprint check backs up new downloads). Screen to be applied only as report/ranking + fingerprint-backed downloads. SPEC T15 section is in working tree (commit with T8).

## Screen policy (supervisor, 2026-12-05 ~00:10)
- Tuned screen MAY gate tonight's new downloads (<=50). It may NOT remove/replace/move any existing video; for existing videos it only writes a flag list (song, video title/channel, reason) in the report.
- Held-out numbers (precision 97.6%, false-reject 3.4% n=29) are as measured BEFORE any 'fc' fix. I did not fix standalone 'fc' (no untested change).
- 03:01 usage limit reset; T8 agent a592dde63203d1af6 resumed via SendMessage (asked to report within ~60 min). T15 committed earlier. Remaining: T8 result -> bar check -> T18 dry run (offset writes only if bar met by ~05:00, else dry-run + BLOCKED) -> screen flag list for existing videos -> new downloads (<=50, screen+fingerprint gated) -> T19 -> T20 report. Cron 93c412f6 still active.
- 03:15 T8 DONE+committed. Held-out synthetic (odd songs): accepted 97.6% of clean/codec/level/bandpass positives, 100% within 50ms (max 2ms), B agrees 100%, 0/100 negatives accepted => BAR MET on synthetic. Real (T8 harness): 201/260 accepted (77%), B agrees 201/201, vs 117 existing: 22 within 20ms, 31 within 50ms; 86 differ >50ms (52 are multiples of 64ms, 17 are 0/unset, 16 hand-set round, 1 other). Caveat: A and B share the stem-sum reference and sign, so sign is unverified by an independent method -> doing Step 4 chroma cross-check. Official real eval_offset rerun running (started 03:02, ~80 min; pid 35964). Cron 93c412f6 active.
- 03:33 Step 4 chroma cross-check committed: 49/49 within 30ms of A (max 12.8ms), sign test passes (+3s intro => +3000). Sample only 49 A-accepted rows were cached at the time. Waiting on eval_offset --only real (pid 35964) to finish -> then T18 dry run.
- 03:44 Offset acceptance bar MET (synthetic held-out + real B 201/201 + chroma 49/49). Smoke dry-run on Test root OK. Queued nightq job chv-t18-dry-run (run-id dry-20261206); starting queue. Next: review plan.jsonl diff; then --apply (backup root M:\_ch_sync_backups\<id>), downloads <=50 gated by screen+fingerprint; existing videos only flagged.
- 06:11 Dry run (runs/dry-20261206) stopped manually after resync+screen done (download phase was searching ALL ~5300 folders in dry-run; wasteful — apply must use --cap 50 and stop at budget). Resync plan: would_write 226 (117 unset/zero existing; 58 changes <=500ms; 51 changes >500ms, some flips of tens of seconds e.g. -26880 -> +30968; existing -26880 is a multiple of 64ms = v1 signature, likely stale/wrong), agrees_existing 24, reject 41, review 26, silent_video 575, error 3 (path None bug: Avenged Sevenfold Chapter Four, Papa Roach Scars, Three Days Grace Break). Running third-method chroma check on the 51 big-delta rows (.cache/t8/big_delta_check.py -> big_delta_check.json). Policy: apply unset/zero + <=500ms; apply >500ms only if chroma agrees AND existing is v1-signature (multiple of 64, not round 100); hand-set round >500ms held for Aaron.
- 06:17 Chroma on 51 big-delta rows: 50/50 agree with A (1 error); 46 have v1-signature existing values (multiples of 64, non-round) => stale v1 writes. Added hold rule (>500ms change to non-v1-signature existing value is HELD for review) + no_reference_audio fix; committed. Starting APPLY resync: run-id apply-20261206, backup root M:\_ch_sync_backups\apply-20261206.
- 06:21 APPLY resync done: 221 offsets written (backup M:\_ch_sync_backups\apply-20261206, manifest 1106 lines), held_handset_large_delta 5, agrees 24, reject 41, review 26, silent 575, no_reference_audio 3. restore_backup dry-run: restore 550, quarantine 3, conflicts 0, errors 0. Spot-check 3 inis: only video_start_time line differs. Next: download phase (--apply --phase download --cap 50, run-id apply-20261206-dl), then screen flag list + T20 report.
- 06:22 download phase attempt 1: 11 fetches all HTTP 403 (old yt-dlp 2026.7.4) -> stopped; upgraded yt-dlp in .venv to 2026.12.06; 1 diagnostic fetch OK (counted in budget: used 12/50). Rerunning download phase run-id apply-20261206-dl2.
- 06:36 ALL STEPS DONE. Downloads: 28 ok, budget 50/50. REPORT written: tasks/overnight-2026-12-05-REPORT.md. Checkpoint reached; nothing further.
