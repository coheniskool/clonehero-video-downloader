# SPEC — Video sync v2: offset accuracy, wrong-video screen, safe library run

Date: 2026-12-05. Branch `overnight/video-sync-2026-12-05`. Interpreter: `.venv/Scripts/python` (numpy 2.3.5).
Inputs: `AUDIT-video-sync.md`, `research/audit/audit_measure.csv`, `.cache/library_scan.json`.
Status: design authority for tonight. Numbers marked **[cal]** are initial values that task T8/T15
may retune from measured data only, and must record the old value, the new value, and the data that justified it.

## 0. Objective and scope

1. Compute `video_start_time` for every video that **has an audio stream** (269 existing + new downloads)
   to within 10 ms of truth, with a confidence that separates right from wrong.
2. Never replace a good existing value with a worse one.
3. Screen out wrong videos (lyric, gameplay, cover, live-mismatch, wrong song) for new downloads, and
   report suspected wrong videos among existing ones.
4. Do a real library run with a full backup, manifest and tested restore.

Out of scope tonight: re-encoding any video; syncing silent videos (563) by visual methods; mixing stems
when no full-mix `song.*` exists (→ `no_reference_audio`); touching `delay`/chart `Offset`; deleting or
moving any library file.

**Sign convention (unchanged, tested):** define lag `L` so that song time `t` is heard at video time `t + L`.
`video_start_time = round(L * 1000)`. Positive = skip into the video (video has an intro); negative = delay
the video. `compute_offset` (v1) negates audio_offset_finder's `time_offset`; v2 computes `L` directly and must
pass the same sign tests (`tests/test_compute_offset_sign.py`) plus the synthetic intro test in §C.

## A. Offset algorithm v2 (`offset_v2.py`)

### A1. Decode
- ffmpeg → mono float32, **16 000 Hz**, piped (`-f f32le -`), never a temp file in the song folder
  (v1 writes `_offset_temp.wav` into the library; v2 must not). Reference = `find_song_audio()` (full mix only).
- ffprobe first: no audio stream in video → status **`silent_video`** (settled; no guess, no write).
  No reference audio → `no_reference_audio`. Decode failure → `error` (retried next run).
- Durations: `song_dur` = ffprobe of the song audio (fallback ini `song_length`/1000); `video_dur` = ffprobe.

### A2. Feature
- Onset-strength envelope: `librosa.onset.onset_strength(y, sr=16000, n_fft=1024, hop_length=64,
  n_mels=64, lag=1, max_size=3, aggregate=np.median)` → **4 ms frames**. Median aggregation and the
  `max_size=3` (SuperFlux-style) filter make it robust to EQ/level/codec differences and vibrato.
- Normalise per track: subtract a 0.5 s centred moving average, divide by the track's global std,
  clip to ±6. No other feature in method A (chroma is not used; independence is provided by method B).

### A3. Windows
- `N = clamp(round(song_dur / 25), 6, 10)` windows of **20 s** taken from the **song** envelope, centres
  evenly spaced over [8 %, 92 %] of `song_dur`.
- A window is *valid* if song RMS over it > −45 dBFS and envelope std (pre-clip) > 0.2× track median
  window std. Fewer than 4 valid windows → `low_information` (review).

### A4. Search
- Bounded lag range (primary): `L ∈ [−30 s, max(30 s, video_dur − song_dur + 30 s)]`, also `t + L` must lie
  inside the video.
- For each window: normalised cross-correlation (Pearson, sliding local mean/energy of the video envelope via
  cumulative sums; numerator via `scipy.signal.fftconvolve`) over the whole bounded range at 4 ms.
  Record `ρ_i` (peak NCC), `L_i` (peak lag), `m_i = ρ_i − ρ2_i` where `ρ2_i` is the best peak outside ±250 ms of
  the main peak.
- Sub-frame refine: parabolic interpolation over the 3 NCC samples at the peak → `L_i` resolution ≤ 1 ms
  (accuracy target is §C, not the resolution).
- Wide fallback: if the bounded result's `conf < 0.40` [cal], rerun with `L ∈ [−0.3·song_dur, video_dur − 20 s]`.
  A fallback result can be at most `review` unless `conf ≥ 0.85` and method B agrees (§A7).

### A5. Consensus
- Cluster valid-window lags: sort, single-linkage with tolerance **25 ms**. Main cluster `C` = largest
  (tie → higher summed ρ).
- `offset = ρ-weighted median of L_i in C`. `spread = MAD of L_i in C` (ms).
- Majority: require `|C| ≥ max(4, ceil(0.6 · N_valid))` for `ok`.
- **Edit flag** `edit_suspected`: a second cluster with ≥ 2 windows whose lag differs from `C` by > 250 ms,
  or windows sorted by song time show a step change > 250 ms. Status `review`; proposed offset = the cluster
  containing the earliest valid window (start-of-song sync is what the player sees first); never auto-written.
- **Drift flag** `drift_suspected`: linear fit of `L_i` (in C plus near-misses within 500 ms) vs window time
  has |slope| > 0.25 ms/s (≈ 50 ms across 200 s). Status `review`. VFR is never re-encoded tonight; the ffprobe
  `vfr` probe is recorded as an informational flag only and does **not** by itself block a write.

### A6. Confidence (0..1)
```
f   = |C| / N_valid
g   = clip((median ρ_i over C − 0.10) / 0.30, 0, 1)      # same recording ≈ 0.5–0.9, unrelated ≈ 0.05–0.15
h   = clip(median m_i over C / 0.15, 0, 1)                # peak dominance
conf = f · sqrt(g · h)
```
Bands [cal]: **accept ≥ 0.70**, **review 0.40–0.70**, **reject < 0.40**. Accept also requires: `|C|`
majority met, `spread ≤ 10 ms`, no edit/drift flag, sanity bounds pass. Calibration rule for T8:
choose the accept threshold as the lowest value at which **0 of ≥ 200 wrong-song pairs** are accepted and
report the share of synthetic positives that pass (target ≥ 95 %).

### A7. Method B cross-check (`offset_envelope.py`) — independent feature and algorithm
- ffmpeg mono 8 kHz → `abs` → 4th-order Butterworth low-pass 20 Hz (`sosfiltfilt`) → decimate to **1 kHz**
  amplitude envelope → `log1p(100·x)` → subtract 200 ms moving average.
- One global `scipy.signal.correlate(method="fft")` over the same bounded range (no windows), parabolic refine
  → `B` (ms), plus its peak z-score.
- **Agreement** `X = |offset − B| ≤ 30 ms`. v1 (`compute_offset`, 16 ms quantised) is logged as a third opinion
  only, never used in decisions.

### A8. Sanity bounds
`−30 000 ≤ offset ≤ video_dur − 20 000` ms and `offset ≤ (video_dur − song_dur)·1000 + 30 000`. Fails →
`implausible_magnitude` (review). This replaces v1's `0.3·song_length` rule for v2, which wrongly rejects real
long intros (Taylor Swift: existing +120 500 in a 357 s video for a 222 s song).

### A9. Never-overwrite rule (`sync_policy.decide_write`)
Inputs: existing `E` from song.ini (`None` if key absent; `E == 0` treated as unset but reported), its
origin, new `N`, `conf`, `X`, flags, fingerprint verdict (§B3, if available).
Origin of `E`: `v2` if `video_meta.json["offset_v2"]` records this exact value (has a v2 confidence);
otherwise `unrecorded` — this includes human values (multiples of 100 ms get **no** credit) and v1 writes
(v1 z-scores are not on the v2 scale).

| Case | Write N iff | else status |
|---|---|---|
| status ≠ ok, or conf < accept | never | `low_confidence` / flag status |
| E unset | conf ≥ accept and (X or conf ≥ 0.85) | `review` |
| \|N − E\| ≤ 20 ms | never (keep E) | `agrees_existing` |
| 20 < \|N − E\| ≤ 500 ms | conf ≥ accept and X and spread ≤ 10 ms | `review` |
| \|N − E\| > 500 ms | conf ≥ 0.85 and X and fingerprint ≠ `different` and no flags | `review` |
| E origin `v2` (any delta > 20 ms) | above row's rule and conf ≥ conf_old + 0.05 | `review` |

Written value is the integer `round(N)`. Every decision (written or not) is persisted to
`video_meta.json["offset_v2"] = {offset_ms, conf, spread_ms, n_windows, n_cluster, method_b_ms, agree,
flags, existing_ms, decision, algo_version, updated_at}` (merged, never overwriting other keys).
Rerunning on unchanged inputs gives the same N, so `agrees_existing` makes the run idempotent.

## B. Wrong-video screen (`video_screen.py`)

### B1. Tier 1 — metadata (free)
Source: yt-dlp `extract_flat` search with **`ytsearch8`** (was 3) keeping `title, channel, channel_is_verified,
duration, view_count, description`; for existing videos, `extract_info(url, download=False)` on the stored URL.
Text = casefolded, punctuation → space, whitespace collapsed. **Owned words:** any keyword that also occurs in
the chart's own `name`, `artist`, `album` or folder name is ignored (e.g. "Live", "Cover Me", "Remastered"
charts, "Welcome To The Jungle (Live)").

Hard reject (unless owned), title or channel; whole-word/phrase match:
`lyric, lyrics, lyric video, karaoke, gameplay, playthrough, clone hero, rock band, guitar hero, rocksmith,
yarg, fortnite festival, full combo, fc, 100%, expert+, chart preview, custom song, reaction, reacts, tutorial,
lesson, how to play, guitar cover, drum cover, bass cover, piano cover, vocal cover, tabs, backing track,
no vocals, instrumental, nightcore, slowed, sped up, reverb, 8d, 1 hour, 10 hours, loop, full album` plus the
existing difficulty regex. Description is checked only for `clone hero|rock band|guitar hero|karaoke`
(descriptions mention "lyrics" too often to use more).

Soft penalties (unless owned): `live` −25, `cover` −30, `acoustic` −25, `remix` −25, `official audio`/`audio`
−15 (static-image video), `visualizer` −20, `demo` −15, `extended` −15, `radio edit` −10, `remaster(ed)`, `4k`,
`restored`, `anniversary` −10 and set `edition_flag`.
Bonuses: channel ≈ artist (SequenceMatcher ≥ 0.85 after stripping "vevo"/"official") +20; channel ends with
`VEVO` +20; `channel_is_verified` +10; channel ends with `- Topic` −15 (auto-generated static-image audio);
`official video|official music video` +20. Base = existing `calculate_confidence` (kept). Final score clamped 0–100.
Ranking: score desc; among candidates within 5 points, higher `view_count` wins.
Pass rule for downloading: no hard reject and score ≥ 70 (the existing default threshold).

### B2. Tier 2 — duration (free)
`Δ = video_dur − song_dur` (song audio file duration; flat-search duration for candidates).
- pass: **−10 s ≤ Δ ≤ +45 s**
- soft (−20, existing → `suspect`): −25 s ≤ Δ < −10 s, or +45 s < Δ ≤ +150 s
- hard reject: Δ < −25 s, Δ > +150 s, or `video_dur > 2.5 · song_dur`
Basis: library Δ percentiles are 5 % −13 s, 50 % +0.2 s, 95 % +55 s; known-good long intro +135 s stays soft.

### B3. Tier 3 — audio fingerprint (needs audio)
- `fpcalc -raw -json -length <ceil(dur)+1>` on song audio and on video/candidate audio (explicit length, do
  not rely on `-length 0`). Items ≈ 0.1238 s each. Cache the integer arrays.
- Similarity: for each integer shift `k` whose seconds `k·0.1238` lie in the §A4 bounded lag range, overlap
  `n ≥ 240` items (~30 s; ≥ 120 if the shorter file is short), `BER(k) = popcount(xor)/(32·n)`.
  `sim = 1 − min_k BER(k)`; also record `k*` (gives a coarse offset ±124 ms, a third sanity check).
- Verdicts [cal]: **match ≥ 0.65**, **uncertain 0.58–0.65**, **different < 0.58** (unrelated audio ≈ 0.50).
  T15 calibration: threshold = lowest value with ≤ 1 % false matches on ≥ 200 cross-song pairs.
- A fingerprint match **never overrides** a tier-1 hard reject (a lyric or gameplay video can carry the studio
  audio and still be the wrong video).

### B4. Download cap and candidate audio
- Cap: **50 yt-dlp media fetches** for the whole night, any outcome counts. Metadata-only extraction is free but
  throttled (≥ 1.5 s between calls; stop the metadata stage after 3 consecutive errors/429s).
- No separate audio-only fetch: the candidate is downloaded once, as the full merged video (existing format
  string), into staging `.cache/staging/<folder_key>/`. Tier 3 + offset v2 run there. Pass → copy into the song
  folder as `video.<ext>` (temp name + `os.replace`, hash-verified, manifest `create`). Fail → stays in staging
  (outside the library; not deleted), report row, next candidate. Max **2 fetches per song**.
- Accept a staged video iff tier 3 `match`, or (`uncertain` and offset v2 `conf ≥ accept` and `X`).

### B5. Screening existing videos (report only)
For each existing video (non-skipped folders): tier 1 from metadata re-fetch when `video_meta.json` has `url`
(626), tier 2 from local durations (all), tier 3 when the video has audio (331, 269 with reference).
Verdict: `likely_wrong` = any hard reject, tier-2 hard reject, or fingerprint `different`;
`suspect` = soft score total ≤ −25, tier-2 soft, or fingerprint `uncertain`; else `ok`; silent with no URL →
`duration_only`. Output `runs/<run_id>/wrong_video_report.csv`
(`folder, verdict, reasons, title, channel, url, video_dur, song_dur, delta_s, fp_sim, fp_shift_s, has_audio`).
Nothing is moved, deleted or rewritten because of this report.

## C. Measurement design (no playtest)

### C1. Synthetic ground truth (`tools/make_synthetic.py` → `.cache/synth/`, `truth.csv`)
- 20 reference songs from the 269 (stratified: 5 quiet/sparse, 5 dense rock, 5 vocal-heavy, 5 electronic).
- Variants via ffmpeg (sample-exact `adelay`/`atrim`): offsets {−5000, −1234, −37, 0, +13, +250, +4321,
  +30 000, +95 000} ms; positive offsets prepend an intro (alternating silence / 10 s of a different song /
  pink noise); tail truncated 0–10 s. Degradations (crossed with 3 offsets each): AAC 96k, Opus 64k, band-pass
  200–4000 Hz, −10 dB, pink noise SNR 10 dB, overlay of another song at −12 dB (music-video dialogue/SFX proxy).
- Structural: 3 s removed at 50 % (→ must flag `edit_suspected`); `atempo=1.002` (→ `drift_suspected`).
- Negatives: ≥ 200 wrong-song pairs (song A reference vs song B video audio, from the 269).
- Targets: |err| ≤ **5 ms** for ≥ 95 % of clean/codec/level variants; ≤ **10 ms** for ≥ 95 % of noise/overlay
  variants; max |err| ≤ 20 ms among accepted; **0** accepted negatives; edit flagged ≥ 90 %; drift flagged on
  atempo 1.002; sign test: intro +4321 ⇒ offset ≈ +4321.

### C2. Independent cross-check on real videos
Run A and B on all 269. Report agreement rate (`|A − B| ≤ 30 ms`), the list of disagreements, v1 vs A, and
the distribution of `A − existing`. Target: ≥ 85 % agreement among A-accepted; any accepted-but-disagreeing
case is not written (rule A9 already requires X for changes).

### C3. Wrong-video classifier evaluation (`tools/eval_screen.py`)
- Ground truth, built honestly and **before** the classifier is run on it:
  1. Metadata re-fetch for the 626 stored URLs (free) → `.cache/meta_refetch.jsonl`.
  2. Sample 150 (all with audio first, then random) → a **separate labelling agent** sees only ini artist/title/
     album and the video title/channel/description, never the classifier, and labels `right | wrong_kind
     (lyric/gameplay/cover/live-mismatch/static) | wrong_song | unsure` → `research/eval/screen_labels.csv`.
  3. Fingerprint truth for those with audio: `match` vs `different` (independent of title text).
  4. Known-negative queries (metadata only): `"<artist> <title> clone hero"`, `"... lyrics"`, `"... karaoke"`
     for 20 songs; results whose title states the intent count as negatives.
- Metrics: hard-reject precision (target ≥ 95 %), false-reject rate on `right` videos (target ≤ 2 %), recall on
  `wrong_kind` (report), duration-tier false-reject rate on fingerprint-matched videos (target ≤ 2 %).
  `unsure` labels are excluded and counted.

### C4. Verified vs hoped-for (report sections)
- **Verified:** synthetic accuracy (C1), A/B agreement (C2), classifier metrics on labelled set (C3), backup
  restore round-trip (D3 test), counts of writes/keeps/reviews.
- **Hoped-for (unverified without playtest):** that computed offsets look right in Clone Hero's decoder; that
  `agrees_existing`/written values beat human values by feel; screening of silent videos with no URL.
- Morning artefact: `runs/<run_id>/playtest_list.csv`, 10 songs spanning delta buckets (0–50, 50–250, > 500 ms,
  new downloads) for Aaron to check in-game.

## D. Safety, backup, caching

### D1. What may be touched
- song.ini: **only the `video_start_time` line**, via a bytes-level patch (`backup_tools.write_video_start_time`)
  — `patch_song_ini` reads with `errors="ignore"`, which silently drops non-UTF-8 bytes. Regex on bytes:
  `rb'(?im)^([ \t]*)video_start_time([ \t]*=[ \t]*)[^\r\n]*'`; if absent, insert after the `[song]` header using
  the file's own line ending. Post-write check: every other line byte-identical, else restore immediately and
  mark `error`.
- `video_meta.json`: merged write (atomic), never wholesale; `save_video_metadata` is changed to merge.
- New files: `video.<ext>` (+ its `video_meta.json`) only in folders that have **no** video file of any
  extension in `VIDEO_FILE_EXTENSIONS`. Existing videos: never modified, re-encoded, renamed or moved.
- Skip folders: name matches `\[dup\d*\]`, any path component `_needs_review` or `_duplicates_review`,
  `.sng` packages, folders without a song.ini.

### D2. Backup tree and manifest (`backup_tools.py`)
- Root `backups/<run_id>/` in the repo (gitignored), `run_id = YYYYMMDD-HHMMSS`.
  `files/<drive letter>/<path below drive>` mirrors originals (e.g. `files/M/_Organized/Songs/X/song.ini`).
- `manifest.jsonl`, append-only, fsync per line, two records per operation:
  `{"ts","run_id","op_id","phase":"pre","action":"modify|create","path","backup_path"|null,"sha256_before"|null,
  "size_before"|null}` then `{"ts","op_id","phase":"post","sha256_after","size_after","status":"ok|failed"}`.
  Backup copy is written and its hash verified **before** the original is touched.

### D3. `restore_backup.py <run_dir> [--apply] [--only GLOB] [--force]`
- Dry-run by default: prints each planned action and a summary; exit 0.
- Replays operations in reverse `op_id` order. `modify`: requires current sha == `sha256_after` (else
  `conflict`, skipped unless `--force`) and backup sha == `sha256_before`; restores by temp copy + `os.replace`,
  then verifies sha == `sha256_before`. `create`: moves the created file to `<run_dir>/restore_quarantine/...`
  (never deletes). Ops with no `post` record: restore if current sha differs from `sha256_before`.
- Writes `<run_dir>/restore_log.jsonl`; non-zero exit on any conflict or hash mismatch.
- Test: fixture library in tmp → run a fake apply → restore → byte-identical tree.

### D4. Logging
`runs/<run_id>/events.jsonl`, one record per folder per stage: `{ts, folder, stage(offset|screen|download|write),
status, offset_ms, existing_ms, delta_ms, conf, spread_ms, method_b_ms, agree, fp_sim, flags, decision, action,
wall_s}`; plus `run.log` (human) and end-of-run `summary.csv` and `review.csv`.

### D5. Cache (`run_cache.py`)
- Key `sha1(abs_path | mtime_ns | size)` per input file; pair results keyed by both inputs + `algo_version`.
- `.cache/v2/feat/<key>.npz` (onset envelope 4 ms, 1 kHz envelope, durations, has_audio),
  `.cache/v2/fp/<key>.json`, `.cache/v2/win/<pairkey>.json` (per-window `L_i, ρ_i, m_i`, method B, raw).
- `--rescore`: recompute consensus, confidence and decisions from cached window records only (no decoding), so
  T8/T15 threshold changes cost seconds.
- Download budget `.cache/download_budget.json`: `{"cap":50,"used":n,"fetches":[{ts,folder,url,kind,result}]}`;
  incremented and saved (atomic) **before** invoking yt-dlp; refuse at `used ≥ cap`; single writer process.

### D6. New-download selection
Eligible folder: not skipped (D1), no video file, `find_song_audio` finds a full mix, song.ini has `song_length`,
not attempted before in the budget log. Order: `F:\Clone Hero\Library\Songs` first, then
`M:\_Organized\Songs` shuffled with seed 20261205. Pipeline per folder: ytsearch8 → tier 1 + tier 2 on all
candidates → best passing candidate (none → `no_candidate`, costs 0 fetches) → staged download (1 fetch) →
tier 3 + offset v2 → accept (B4) and write offset via A9 (E unset) → else second candidate (max 2).
Stop at cap.

### D7. Execution
Feature extraction in a `ProcessPoolExecutor(4)`; all library writes and manifest appends in the main process
only. `tools/run_library.py` is **dry-run by default**; `--apply` enables writes; `--roots`, `--only-existing`,
`--downloads N`, `--rescore`, `--limit`. Order: `M:\_Organized\Test` → F: → M:.

## E. Module layout and integration

New files: `offset_v2.py` (A1–A6, A8), `offset_envelope.py` (A7), `sync_policy.py` (A9),
`video_screen.py` (B1–B3, B5), `backup_tools.py` (D1–D2), `restore_backup.py` (D3), `run_cache.py` (D5),
`tools/make_synthetic.py`, `tools/eval_offset.py`, `tools/meta_refetch.py`, `tools/eval_screen.py`,
`tools/run_library.py`. Add `backups/`, `runs/`, `.cache/` to `.gitignore`.

Minimal `CH-VideoScript.py` edits:
1. `search_youtube_candidates`: `ytsearch8`; keep channel/verified/duration/views/description; call
   `video_screen.screen_candidate(entry, ini_fields, song_dur)` and drop hard rejects; sort per B1.
2. `apply_audio_offset`: if `offset_v2` imports, delegate to `offset_v2.apply(song_folder, dry_run, run_ctx)`
   (A + A9 + D1 write path); the VFR re-encode call is removed from the v2 path. v1 code stays as fallback.
3. `save_video_metadata`: merge into existing JSON instead of overwriting.
4. `download_video_if_needed`: check/increment `run_cache.DownloadBudget`; refuse when exhausted.
5. Main loop: skip `[dupN]` / review folders (D1).

### Task table (for `/plan`)

| ID | Task | Inputs → outputs | Deps | Par. | Tier |
|---|---|---|---|---|---|
| T1 | This spec | audit, code → `SPEC-video-sync.md` | – | – | Opus (done) |
| T2 | `backup_tools.py` + `restore_backup.py` + round-trip tests | D1–D3 → modules, `tests/test_backup_restore.py` | T1 | yes | Sonnet med |
| T3 | `run_cache.py` (keys, cache dirs, DownloadBudget) + tests | D5 → module, tests | T1 | yes | Sonnet med |
| T4 | `offset_v2.py` core (A1–A6, A8) + unit tests on in-memory signals incl. sign | A → module, tests | T1 | yes | Sonnet med |
| T5 | `offset_envelope.py` method B + tests | A7 → module, tests | T1 | yes | Sonnet med |
| T6 | `tools/make_synthetic.py` corpus + `truth.csv` | C1, 20 songs → `.cache/synth/` | T1 | yes | Sonnet med |
| T7 | Run `tools/eval_offset.py` on synthetic + negatives + 269 real (A, B, v1) | T4–T6 → `research/eval/offset_*.csv` | T3,T4,T5,T6 | – | Haiku low |
| T8 | Calibrate A6/A4 constants from T7 (rescore only) | T7 → constants + note in this spec | T7 | – | **Opus** |
| T9 | `sync_policy.decide_write` + table-driven tests for every A9 row | A9 → module, tests | T1 | yes | Sonnet med |
| T10 | `video_screen.py` tiers 1–2 + tests (owned words, Live/Cover Me cases) | B1–B2 → module, tests | T1 | yes | Sonnet med |
| T11 | `video_screen.py` tier 3 fpcalc + similarity + tests | B3 → functions, tests | T3 | yes | Sonnet med |
| T12 | `tools/meta_refetch.py` (626 URLs, throttled, free) | B5 → `.cache/meta_refetch.jsonl` | T1 | yes | Sonnet med |
| T13 | Blind labelling of 150 titles + known-negative queries | C3 → `research/eval/screen_labels.csv` | T12 | – | Sonnet med (separate agent) |
| T14 | Run `tools/eval_screen.py` | T10,T11,T13 → `research/eval/screen_metrics.md` | T10,T11,T13 | – | Haiku low |
| T15 | Review keyword lists / duration / fp thresholds from T14 | T14 → constants + note | T14 | – | **Opus** |
| T16 | CH-VideoScript integration (5 edits) + tests | E → edits, tests; full suite green | T2–T5,T9–T11 | – | Sonnet med |
| T17 | `tools/run_library.py` orchestrator (D4, D6, D7, B4, B5) | → tool, tests on fixture library | T16 | – | Sonnet med |
| T18 | Dry run: Test root, then full library; check counts | → `runs/<id>/` | T8,T15,T17 | – | Haiku low |
| T19 | `--apply` run + `restore_backup.py` dry-run verification (0 conflicts) | → writes, manifest | T18 | – | Haiku low |
| T20 | Morning report (verified vs hoped-for, review list, playtest list) | runs, evals → report | T19 | – | Sonnet med |

Parallel groups: {T2, T3, T4, T5, T6, T9, T10, T12} immediately; T11 after T3; T13 after T12.
One commit per task. T19 writes to the library (pre-authorised by Aaron: backup + manifest + tested restore).

## T15 screen tuning (2026-12-05)

Discipline: rules tuned on the 75 labelled rows with **even** numeric `row_id` only (per-row errors inspected
there); the 75 **odd** rows are held out and were read only as aggregate metrics
(`tools/eval_screen.py --split even|odd|all`). Caveat: the T14 baseline report already listed its 5 false
rejects by row, including odd rows, before tuning began; no rule below was added for an odd row.

Changes to tiers 1-2 (`video_screen.py`):
- **Duration (B2):** hard short-side bound `DUR_HARD_SHORT = -60 s` (was −25). Soft stays −60..−10 and
  +45..+150; `DUR_HARD_LONG = 150`, `DUR_HARD_RATIO = 2.5` unchanged. Reason: official music-video edits run
  25–45 s shorter than the album track; they now go to soft (−20) and the fingerprint decides.
- **Performance keywords** (title only, hard unless owned): `live, cover, acoustic, remix, unplugged`, plus a
  venue marker `" @ <word>"` (owned via "live"). Exceptions: `cover art` is not a cover; `live` in a title
  that also says `official video` / `official music video` is soft `LIVE_WITH_OFFICIAL_PENALTY = -25`
  (live-footage videos often carry the studio audio). These words were removed from the soft list.
- **Hard keywords added:** `rb1 rb2 rb3 rb4 rbn fbfc pro drums pro keys pro guitar` (owned words still
  exempt, e.g. "(RB3 version)" charts).
- **Difficulty regex:** `hard rock` is not a difficulty term.
- **Description:** hard only for `clone hero`, `guitar hero`, `karaoke` and `rock band <1-4|dlc|blitz|rivals|
  unplugged|vr>`; a bare `rock band` (genre) is soft `DESC_ROCK_BAND_PENALTY = -15`; `rock band network`
  (artists promoting their RBN release) is ignored.
- **Base score:** if the whole normalised song name occurs in the title, the name-similarity part is the full
  40 (plain "Artist - Song" uploads now reach the pass score 70).
- `PASS_SCORE = 70`, `TIE_WINDOW = 5` unchanged.

Results (tiers 1-2; `research/eval/screen_metrics.md`):

| set | reject precision (≥ 95 %) | false-reject on right (≤ 2 %) | wrong recall by reject | wrong passed | cover/live reject recall |
|---|---|---|---|---|---|
| baseline, all 150 | 93.8 % (75/80) | 8.8 % (5/57) | 80.6 % | 2.2 % (2/93) | 12.5 % (2/16) |
| tuning (even) | 100 % (41/41) | 0 % (0/28) | 87.2 % | 0 % (0/47) | 4/8 |
| **held-out (odd)** | **97.6 % (40/41)** | **3.4 % (1/29)** | **87.0 %** | 13.0 % (6/46) | 4/8 |

Held-out verdict: precision target **met**; false-reject target **not met** (1 of 29 right videos; with
29 rows any single error exceeds 2 %). Wrong videos passing tier 1-2 rose on held-out (baseline odd 2/46 →
6/46), most likely from the base-score change; new downloads still pass through tier 3 (fingerprint) before
being accepted. Duration-tier hard rejects on right videos: 0/57.

## T8 calibration (2026-12-06, offset_v2 `v2.1`, method B `envB2`)

### Root causes of the T7 result (A ok on 0/580 synthetic positives, bimodal errors)
1. **Wrong reference audio (dominant, real and synthetic).** 186 of 269 library charts are multitrack: `song.ogg`
   is only the backing stem and is digital silence for most of the song (e.g. s19: audible for the first 10 s
   of 313 s). A1 said "reference = full mix" but used `song.ogg`. Fix: `offset_v2.reference_stems()` /
   `decode_reference()` sum song + guitar/rhythm/bass/keys/drums[_N]/vocals[_N]/harmonies (not crowd,
   preview); an undecodable extra stem is skipped, a failing `song.*` is an error. Used by A and B.
2. **A2 onset feature with `aggregate=np.median`** gives an envelope that is exactly 0 on most frames (fewer
   than half the mel bands rise at once), so window std ≈ 0, windows marked invalid, and NCC peaks sit on a
   few spikes. Fix: `aggregate=np.mean` (librosa default); same-recording window ρ went from ~0.3–0.7 to ~0.95.
3. **Synthetic generator semantics (demonstrably wrong, fixed in `tools/make_synthetic.py`).** Videos were
   cut from `song.ogg` only (22 literally silent files) and from the first 120 s, while the reference was the
   full 3–10 min song: `video_dur − song_dur` was −100 s or so, so the A4 lag bound, the A8 sanity bound
   (`implausible_magnitude` on nearly every row) and window placement (most windows beyond the video) were
   all wrong for the corpus, not for real videos. Now: source = stem mix, and the exact clipped mix is written
   to `refs/<id>.flac` and named as `ref_song`. New corpus: `.cache/t8/synth/` (same 20 songs, same seed);
   the old `.cache/synth/` is left untouched and should not be used.
4. **Edge windows counted as failures.** For a negative offset the first window starts before the video;
   for a truncated tail the last window ends after it. They could never match yet counted in N_valid
   (f = 4/6 → conf 0.67) and, having a spurious "strong" peak, raised `edit_suspected`. Fix: windows that at
   the consensus lag fall outside the video are *edge* windows, dropped from N_valid and from edit/drift
   evidence; windows are placed only over the song span that can land inside the video for some lag
   (`place_windows`). To keep a 1-window "consensus" from scoring f = 1, `f = |C| / max(N_valid, 4)`.
5. **"Strong" window for edit/drift** now also needs margin ρ − ρ2 ≥ 0.05 (an ambiguous peak is not
   evidence of an edit; this was the cause of a real 100 s test song failing at −1900 ms).
6. Reporting bug in `tools/eval_offset.py`: `agree_AB == 1` compared a CSV string with an int, so
   "A-accepted with B agreement" always printed 0. Fixed; summary now also prints the even/odd song split.

### Final constants (changed from §A in **bold**)
`ONSET_AGG = **np.mean**`, `STRONG_MARGIN = **0.05**` (new), `f = |C| / **max(N_valid, MIN_VALID_WINDOWS=4)**`,
edge-window exclusion (new). Unchanged after calibration: `CLUSTER_TOL_S 0.025`, `G_RHO0 0.10`,
`G_RHO_RANGE 0.30`, `H_MARGIN_RANGE 0.15`, `CONF_ACCEPT 0.70`, `CONF_REVIEW 0.40`, `SPREAD_OK_MS 10`,
`STRONG_RHO 0.25`, `SILENT_RMS_DBFS −70`, lag bounds, sanity bounds, wide fallback (never `ok`).
Accept threshold: on the tuning split the highest negative confidence is 0.21 (all 200 negatives ≤ 0.24);
every clean positive is ≥ 0.997. 0.70 was kept (large margin both ways) rather than lowered to the
minimum that passes, because real videos are messier than the corpus.

### Synthetic results (`research/eval/offset_summary.md`; tuned on even song index, odd held out)
| metric | tune (even) | held out (odd) |
|---|---|---|
| A within 5 ms, clean/codec/level/bandpass | 210/210 | 210/210 |
| A accepted (`ok`), clean/codec/level/bandpass | 210/210 | 205/210 (97.6 %) |
| accepted (all kinds) within 50 ms | 270/270 | 264/264 (max err 2.0 ms) |
| accepted rows where B agrees ≤ 30 ms | 270/270 | 264/264 |
| negatives accepted | 0/100 | 0/100 |
All 580 positives: accepted 534, |err| median 0.1 ms, p95 1.3 ms, max 3.1 ms; `edit_suspected` 20/20;
`drift_suspected` 17/20 (none of the 40 accepted). Held-out non-accepts: 3 rows of the 70 s song (s07; only
3 usable windows → `low_information`) and 2 rows where a tail edge window with ρ ≈ 0.6 raised
`edit_suspected` (review, offset still exact). Seen only on held-out data, so not tuned away.
Acceptance bar (tasks/overnight-2026-12-05.md): ≥ 90 % of accepted within ±50 ms — 100 %; accept rate ≥ 60 %
— 97.6 %; 0 negatives — 0/100. **Met on held-out.** C1 targets (≥ 95 % within 5 ms; 0 negatives) also met.

### Real library (269 videos; A/B from the same code via cached features, `tools/t8_calibrate.py --real`)
- A status: ok 201, review 22, reject 37, silent_video 9. **Accepted 201/260 with audio (77 %); B agrees
  ≤ 30 ms on 201/201** (bar ≥ 80 %: met). A vs B on all rows with both values: 230/260.
- Accepted vs existing `video_start_time` (117 with a value; 18 of them are 0 = unset): ≤ 20 ms 22, ≤ 50 ms
  31, ≤ 250 ms 49, > 1 s 51.
- Disagreements (> 50 ms, 86) classified: **existing = 0/unset 17**; **existing a multiple of 64 ms 52**
  (provenance unknown, consistent with a quantised automated write, not a human round number; for 50/52 the
  A lag fits the durations better — median |video_dur − song_dur − L| 11.9 s for A vs 24.9 s for existing —
  and e.g. Anita Maj: video 104 s longer than the song, A +13.2 s, existing −10.2 s); **hand-set value off by
  50–300 ms 16** (round numbers such as −2000 vs A −2051, −3000 vs −2885; Taylor Swift +120 500 vs +120 189);
  other 1. No case was classed as wrong video or different cut among *accepted* rows: in every one inspected
  (10 listed in the T8 report), all 7–10 windows spread over the whole song give the same lag within ~3 ms and
  B matches, which a wrong video or a re-edited cut would not produce (those land in review/reject with
  `edit_suspected`/`no_majority`, 59 rows).
- Third look: the per-window lags are themselves 7–10 independent alignments across the song; no listening
  check was possible tonight. The sign convention matches the human-set values that agree (Alt-J −1930 vs
  −1929, Strokes −1800 vs −1848, Taylor Swift).

### Still doubtful
- A and B share the reference (stem mix) and the lag sign; B checks the feature and the search, not the
  reference choice. Whether CH applies `video_start_time` with exactly this sign is verified only via the
  agreeing human values above, not by playtest.
- `research/eval/offset_real.csv` is regenerated by the background `eval_offset.py --only real` run
  (file-level API, ~80 min); the numbers above come from the same estimator on cached features (the synthetic
  run shows the two paths give identical results).
- The 52 multiple-of-64 existing values differ from A by 0.1–58 s; A9 already refuses to overwrite
  |N − E| > 500 ms without conf ≥ 0.85, X and a fingerprint check; the policy decision is Aaron's.
