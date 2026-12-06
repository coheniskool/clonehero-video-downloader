# Spec: Chart File Auto-Rename & Verification for clonehero-video-downloader

## Objective

Some song folders in the library contain chart files with numeric-ID-suffixed names instead of the literal names Clone Hero requires — `song_2400.ini` instead of `song.ini`; `notes_454.chart`/`notes_232.mid` instead of `notes.chart`/`notes.mid`. Clone Hero can't load these folders as-is. Today this is found and fixed by hand: triaging `M:\_organized\Test` on 2026-07-12 found 3 of 7 songs affected, and renaming alone was only safe for one of them — the other two had a chart/audio pair belonging to a *different song entirely* attached under the right folder name (e.g. a "Mr. Roboto" folder whose chart's embedded `[Song]` metadata said `Name = "Rock & Roll Feeling"`), which a blind rename would have made worse, not better. Those two were moved by hand into a manual review folder — that's the precedent this spec formalizes.

This feature adds a library-wide scan, mirroring the existing `scan_and_fix_video_library`/`scan_song_folder_video` pattern already in `CH-VideoScript.py`, that detects ID-suffixed `song.ini`/`notes.chart`/`notes.mid` files, verifies the file's actual content matches the folder's stated song before renaming, and renames on a confirmed match or relocates the whole folder to `_needs_review/` at the library root on anything it can't confirm.

**User**: same solo hobbyist, local/interactive/no-auth trust model as the rest of this project.

**Success looks like**: running the scan across the whole library renames every ID-suffixed `song.ini`/`notes.chart`/`notes.mid` whose content is confirmed to match its folder, and relocates every folder it can't confirm, intact, into `_needs_review/` for manual attention — with zero cases, ever, of a wrong chart getting renamed into place under the right label.

## Decisions Made During the 2026-07-13 Bridge Briefing (resolving this spec's own former Open Questions)

These were previously left as "resolve at /plan" — they're resolved now, not deferred again:

- **`needs_review` surfacing mechanism**: physically relocate the whole folder to `_needs_review/` at the library root, mirroring `SPEC-duplicate-detection.md`'s `_duplicates_review/` pattern (both for cross-feature vocabulary consistency, and because this is exactly what the user already did by hand for the two real mismatched cases found in triage — a report-only flag was considered and rejected as inconsistent with established practice and with the sibling dedupe feature).
- **`.chart` fuzzy-match threshold**: require BOTH the `Name` and `Artist` `SequenceMatcher` ratio (×100) against `song.ini` to be **≥ 85**. Set deliberately higher than the existing YouTube-match "high confidence" band (70-89) used elsewhere in this project, because a wrong rename is a less-reversible mistake than downloading a wrong video — err toward `needs_review` over a bad auto-rename.
- **`.mid` audio-duration tolerance**: paired audio duration (via `ffprobe`) must be within **±2000ms** of `song.ini`'s `song_length`.
- **Persistence field naming and a tri-state contract for downstream consumers**: the scan persists `chart_rename_status` in `video_meta.json` with two possible written values, `confirmed_ok` or `needs_review`. **The field's absence means "not yet scanned" and is a distinct third state** — any downstream feature (notably `SPEC-duplicate-detection.md`'s keeper-scoring) MUST treat "absent" identically to `needs_review` for any decision that assumes verified content, never as "assumed clean." This closes a gap the bridge briefing found: treating "no flag present" as "verified good" would let the exact failure mode this feature exists to prevent (a wrong chart under the right folder name) reopen through an unscanned folder instead of a flagged one.

## Correction: The "Never Touch Audio" Assumption Was Wrong

This was checked directly against the official [Clone Hero Wiki](https://wiki.clonehero.net) and the real library, after the rest of this spec was already drafted — the finding changes this spec's scope, so it's documented here rather than silently folded into the sections above.

- **`notes.chart`/`notes.mid`/`song.ini` needing exact literal filenames is confirmed correct** by the official wiki ([Adding Custom Songs](https://wiki.clonehero.net/books/clone-hero-manual/page/adding-custom-songs), [song.ini Guide](https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide)). This spec's core rename targets are right.
- **The "audio stems are prefix-matched, so they're fine as-is" claim (previously in this spec's Boundaries) is NOT confirmed by documentation and appears to be wrong.** Official guidance says audio should be named literally: `song.ogg`/`song.mp3` for the main backing track, and stems named literally by instrument (`guitar.ogg`, `rhythm.ogg`, `bass.ogg`, `vocals.ogg`, `keys.ogg`, `crowd.ogg`, `drums.ogg` or `drums_1.ogg`...`drums_4.ogg` for split multitrack drums). Nothing in the official docs says Clone Hero's engine tolerates arbitrary ID-suffixed audio filenames. That claim was inherited from `clonehero_video_offset.py`'s own `find_song_audio()` — a glob written for *this tool's own* purpose of finding *some* audio file to run offset correlation against, not a confirmation that Clone Hero itself can load that file in-game.
- **Direct inspection of this spec's own reference example proves the point.** `M:\_organized\Test\3 Doors Down - Kryptonite` — previously described below as "the 1 content-confirmed case, safe to auto-rename" — has **no literal-named audio files at all**. Its actual contents: `song_1877.ogg`, four candidate guitar files (`guitar_1760.ogg`, `guitar_1846.ogg`, `guitar_2051.ogg`, `guitar_925.ogg`), two candidate rhythm files (`rhythm_1315.ogg`, `rhythm_647.ogg`), and two mutually-exclusive drum-mixing conventions coexisting (`drums_183.ogg` single-track *and* `drums_1_512.ogg`/`drums_2_512.ogg`/`drums_3_505.ogg`/`drums_4_427.ogg` split multitrack). That's not a simple one-file naming bug — it looks like audio from multiple chart sources got merged into one folder over time. The four other Test-library folders, by contrast, all have clean literal names (`song.ogg`, `guitar.ogg`, `drums_1.ogg`/`drums_2.ogg`/`drums_3.ogg`, etc.) with no ambiguity.
- **Scope correction**: this feature must also detect each required audio stem's naming state, with three outcomes, not blanket-skip audio:
  1. A literal-named file already covers a role → `ok`, untouched.
  2. **Exactly one** ID-suffixed candidate exists for a role, with no literal-named or competing candidate → treat like the `.ini`/`.chart` case: rename, but note there's no embedded metadata to fuzzy-match against, so this is inherently weaker verification than the `.chart`/`.mid` path — lean conservative.
  3. **Multiple candidates for the same role, or an ambiguous/conflicting set (Kryptonite's case)** → `needs_review`, relocate, **never attempt automated disambiguation**. Choosing among several genuine candidate files isn't a renaming problem this spec's tools (fuzzy text match, duration match) can solve reliably — that's a content-identification judgment call for the user.
- **Kryptonite is reclassified.** Its `song.ini`/`notes.mid` renames were fine (each had exactly one unambiguous candidate). Its audio is genuinely ambiguous under the corrected scope above and should be flagged `needs_review` for that reason once this feature covers audio — it is not the fully-resolved "safe" example this spec originally called it.
- **Confirmed by the user (2026-07-13): Kryptonite currently produces no audio in Clone Hero at all.** Not a theoretical risk — this song is already broken. See `tasks/todo.md`'s Task 12 for how this affects the offset feature's own pending playtest (that task's real dry-run data point was computed by correlating against `song_1877.ogg`, a file Clone Hero apparently can't load).

## Second Correction: Album Art Was Missing From Scope Entirely

Found during a 2026-07-14 final-review pass, checking the plan once more against official documentation before `/build` starts.

- **Album art must also be a literal filename** — confirmed via the official wiki ([Other Custom Content](https://wiki.clonehero.net/books/clone-hero-manual/page/other-custom-content)) and multiple guide sources: `album.png` or `album.jpg`, shown in the track-selection screen. This is a **separate concept from the `icon` field** in `song.ini` (a small badge icon referencing a shared/global icon name, not a per-song file) — the two are easy to conflate but are unrelated mechanisms.
- **This spec's original audio-stem scope never covered album art at all — a real gap, not just a hypothetical one.** Direct inspection of the real library shows the exact same ID-suffix bug hitting album art: `Kryptonite` has `album_827.png` (broken), `Mr. Roboto` has `album_822.jpg` (broken), `You Only Live Once` has `album_525.jpg` (broken), while the four clean Test-folder songs correctly have plain `album.jpg`. Every ID-suffixed-chart case found so far *also* has broken album art — it's the same generating bug, hitting more file types than originally scoped.
- **Scope addition**: a lightweight, separate check (Task 3c, alongside Task 3b) for album art naming, following the *simpler* audio-stem outcomes — no embedded metadata or duration to verify against at all, so: zero candidates → fine (album art is expected, not hard-required, so this doesn't block `confirmed_ok`); exactly one ID-suffixed candidate (`album*.png`/`album*.jpg`/`album*.jpeg`) → safe rename (unlike audio, no duplicate album-art candidates have been observed in the real library so far, but the same multiple-candidates-`needs_review` guard applies defensively if that ever occurs); more than one candidate → `needs_review`, same as any other ambiguous case.
- **Complete, authoritative stem-role list** (previously incomplete): per the canonical community reference the official wiki itself links to for this ([Supported Audio Files](https://thenathannator.github.io/GuitarGame_ChartFormats/Chart-File-Formats/Supported-Audio-Files/)), the full reserved set is `preview`, `song`, `guitar`, `rhythm`, `bass`, `keys`, `drums`, `vocals`, `crowd`, plus `drums_1`-`drums_4` and `vocals_1`/`vocals_2`/`vocals_explicit`/`vocals_explicit_1`/`vocals_explicit_2`. This spec's role list is corrected below to the complete set (previously missing `preview` and the `vocals_*` variants).
- **`.sng` format note (low priority, defensive only)**: Clone Hero also supports a single-file `.sng` container format (currently used mainly for the game's own built-in songs, not observed anywhere in this user's library). Since a `.sng` file "cannot be edited manually" and bundles everything, **any folder containing a `.sng` file should be skipped entirely** by both the chart-rename and audio/album-art checks — there's nothing loose to verify or rename, and touching stray loose files that might sit alongside a `.sng` isn't this feature's job. Cheap guard, added defensively since none of this pattern has been observed yet but it costs little to handle correctly now.

## Tech Stack

- Python 3.x, living alongside `CH-VideoScript.py`/`clonehero_video_offset.py`, same interpreter as the rest of the project.
- Detection reuses the shape of `find_song_ini()` (`clonehero_video_offset.py`) but needs to actively flag the ID-suffixed case rather than silently tolerate it (today it just picks the sole `.ini` or prefers a literal `song.ini` name among several — it doesn't know or report that the name itself is a problem).
- `.chart` content check: read the `[Song]` section's `Name`/`Artist` lines as plain text via regex (matching the project's existing byte-preserving-regex philosophy, not a full `.chart` parser) and fuzzy-compare against `song.ini`'s `name`/`artist` using `SequenceMatcher`/`normalize_lookup_value` — both already in `CH-VideoScript.py` (`find_sheet_match`'s matching approach). Threshold: **≥ 85** on both fields (see Decisions above).
- `.mid` content check: standard MIDI files carry no equivalent human-readable song-name text chunk Clone Hero charts reliably populate, so `.mid` folders fall back to comparing the paired audio file's real duration (via `ffprobe`, already a hard dependency) against `song.ini`'s `song_length` (ms), within **±2000ms**.
- No new external dependency — `ffmpeg`/`ffprobe` is already required by the offset feature.
- **Audio stem naming check** (see Correction above): for each Clone Hero-recognized stem role — the complete reserved set per the [Supported Audio Files](https://thenathannator.github.io/GuitarGame_ChartFormats/Chart-File-Formats/Supported-Audio-Files/) reference: `preview`, `song`, `guitar`, `rhythm`, `bass`, `keys`, `drums`, `vocals`, `crowd`, plus `drums_1`-`drums_4` and `vocals_1`/`vocals_2`/`vocals_explicit`/`vocals_explicit_1`/`vocals_explicit_2` — classify the folder's matching files as: one literal match (`ok`), exactly one ID-suffixed candidate and nothing else for that role (rename candidate, weak verification), or multiple/conflicting candidates (`needs_review`, never auto-resolved).
- **Album art naming check** (see Second Correction above): `album.png`/`album.jpg`/`album.jpeg`. Same three-way classification, but simpler — zero candidates is a valid, non-blocking outcome (album art is expected, not hard-required), since there's no embedded metadata or duration to verify a single candidate against.
- **`.sng` guard** (see Second Correction above): if a folder contains a `.sng` file, skip all of the above checks for that folder entirely — nothing to verify or rename in a single-file container.
- Persistence: `video_meta.json` gains `chart_rename_status` (`confirmed_ok` | `needs_review`, absent = not yet scanned — see Decisions above), mirroring the `offset_status`/`SETTLED_OFFSET_STATUSES` precedent, so reruns skip already-resolved folders. A folder is only `confirmed_ok` when the `.ini`/`.chart`/`.mid` check, the audio-stem check, AND the album-art check all pass (or the folder is skipped via the `.sng` guard).

## Commands

```
Run:      python CH-VideoScript.py --scan-chart-names   (exact flag/wiring — standalone vs. folded into
                                                            the existing startup library scan — still open,
                                                            not correctness-affecting; see Open Questions)
Dry run:  python CH-VideoScript.py --scan-chart-names --dry-run   (logs planned renames/relocations, touches nothing)
Test:     pytest tests/ -v
```

## Project Structure

```
clonehero_video_offset.py (or a new clonehero_chart_rename.py — TBD at /plan, not correctness-affecting)
    scan_song_folder_chart_names(song_dir) -> {status, detail}
        Mirrors scan_song_folder_video()'s contract. Statuses: 'ok', 'no_ini',
        'fixed_rename', 'needs_review' (content couldn't be confirmed, or the
        canonical target filename already exists -- see collision guard below),
        'no_chart_file' (ID-suffixed .ini but no notes.chart/.mid found to verify against).
    verify_chart_content_match(song_dir, ini_fields) -> (bool, str)
        .chart path: fuzzy Name/Artist match, >= 85 on both. .mid path: audio-duration
        fallback, within +/-2000ms. Returns (matched, reason) so needs_review folders
        log *why*.
    move_to_needs_review(song_dir, home_folder, reason) -> Path
        Relocates the whole folder intact to _needs_review/ at the library root
        (mirrors SPEC-duplicate-detection.md's move-to-_duplicates_review mechanics:
        same-volume vs. cross-volume detection, destination-verification-before-
        source-removal, and a logged manifest entry -- see that spec's Tech Stack
        for the shared safety contract both features must implement identically).
    scan_song_folder_audio_stems(song_dir) -> {status, detail}
        Classifies each recognized stem role (preview/song/guitar/rhythm/bass/keys/
        drums or drums_1-4/vocals or vocals_1/vocals_2/vocals_explicit(_1/_2)/crowd)
        as: literal match present (ok), exactly one ID-suffixed candidate and nothing
        else (rename candidate), or multiple/conflicting candidates for the same role
        ('needs_review' -- never auto-disambiguated; see Correction above for why
        Kryptonite's four guitar-file candidates are exactly this case).
    scan_song_folder_album_art(song_dir) -> {status, detail}
        Same three-way classification as scan_song_folder_audio_stems(), applied to
        album.png/album.jpg/album.jpeg. Simpler than audio: zero candidates is a
        valid 'ok' outcome (album art isn't hard-required), since there's nothing to
        verify a lone candidate against. Real folders inspected 2026-07-14 show this
        is the SAME generating bug as the audio-stem case, not a separate one --
        every ID-suffixed-chart folder found so far also has ID-suffixed album art.
    is_sng_packaged(song_dir) -> bool
        True if the folder contains a .sng file. All of the above are skipped
        entirely for such folders -- a .sng container bundles and replaces the
        loose-file structure these checks operate on.
    scan_and_fix_chart_library(home_folder) -> None
        Aggregate pass + printed summary, mirrors scan_and_fix_video_library().
        A folder is only fully 'confirmed_ok' when scan_song_folder_chart_names(),
        scan_song_folder_audio_stems(), AND scan_song_folder_album_art() all pass
        (or is_sng_packaged() is True and the folder is skipped).

tests/
    test_chart_rename_detection.py       -> ID-suffix detection against synthetic fixtures
                                             (song_2400.ini, notes_454.chart, notes_232.mid,
                                             and already-correct names that must be left alone)
    test_chart_content_verification.py   -> .chart embedded Name/Artist fuzzy-match against
                                             song.ini at the >=85 threshold, including the real
                                             negative case found in triage (chart says
                                             "Rock & Roll Feeling", song.ini says "Mr. Roboto")
                                             -- must relocate, never rename
    test_chart_rename_mid_duration.py    -> .mid duration-vs-song_length fallback at the
                                             +/-2000ms tolerance, mocked ffprobe output
                                             (matches, mismatches, missing data)
    test_chart_rename_collision.py       -> canonical target filename already exists alongside
                                             an ID-suffixed file -- must relocate to
                                             needs_review, never overwrite
    test_chart_rename_apply.py           -> atomic rename mechanics, --dry-run zero-file-touched
                                             guarantee, resumability via video_meta.json,
                                             tri-state status (confirmed_ok/needs_review/absent)
    test_chart_rename_audio_ambiguity.py -> audio-stem role classification against synthetic
                                             fixtures: one literal match (ok), exactly one
                                             ID-suffixed candidate (rename candidate), and the
                                             real Kryptonite-shaped negative case -- multiple
                                             candidates for the same role (four guitar files)
                                             plus two conflicting drum-mixing conventions in one
                                             folder -- must relocate to needs_review, never guess
    test_chart_rename_album_art.py       -> album-art naming check: zero candidates (ok, not
                                             blocking), one literal match (ok), one ID-suffixed
                                             candidate (rename candidate), multiple candidates
                                             (needs_review); real Kryptonite/Mr. Roboto/You Only
                                             Live Once fixtures as the ID-suffixed positive cases
    test_chart_rename_sng_guard.py        -> a folder containing a .sng file is skipped entirely
                                             by every check above -- zero renames, zero relocations

README.md  -> updated to document --scan-chart-names and what a _needs_review/ relocation means
```

## Code Style

Match the existing project exactly — same shape as `scan_song_folder_video`:

```python
CHART_NAME_MATCH_THRESHOLD = 85       # SequenceMatcher ratio*100, both Name AND Artist must clear this
MID_DURATION_TOLERANCE_MS = 2000


def scan_song_folder_chart_names(song_dir):
	#detects the ID-suffixed naming bug (song_2400.ini, notes_454.chart/mid) found during
	#2026-07-12 library triage -- Clone Hero requires the literal filenames, and a bare
	#rename is only safe once content is confirmed to belong to this folder's song
	ini_files = sorted(song_dir.glob("*.ini"))
	if not ini_files:
		return {"status": "no_ini", "detail": ""}

	target_ini = next((p for p in ini_files if p.name.lower() == "song.ini"), None)
	if target_ini:
		return {"status": "ok", "detail": target_ini.name}

	candidate = ini_files[0]

	#collision guard: never overwrite a correctly-named file that already exists --
	#this can happen if a prior partial run or manual edit left both names present
	if (song_dir / "song.ini").exists():
		return {"status": "needs_review", "detail": f"{candidate.name}: song.ini already exists"}

	matched, reason = verify_chart_content_match(song_dir, parse_song_ini_fields(candidate))
	if not matched:
		return {"status": "needs_review", "detail": f"{candidate.name}: {reason}"}

	target = song_dir / "song.ini"
	candidate.rename(target)
	#notes.chart/notes.mid renamed the same way, same collision guard -- omitted for brevity
	return {"status": "fixed_rename", "detail": f"{candidate.name} -> song.ini"}
```

- Tabs for indentation (matches existing files)
- `{status, detail}` dict return convention, same as `scan_song_folder_video()` — no exceptions for expected outcomes
- One function per discrete step, no classes
- Atomic renames only after content verification AND the collision guard both pass; `Path.rename()` is fine here (same-volume rename, not a cross-filesystem move — no temp-file dance needed, matching how the video scan already does `p.rename(target)`)
- Comments explain *why*, not *what*

## Testing Strategy

Same philosophy as the offset and video-scan features: renaming a chart file wrong is real corruption risk (a mislabeled song plays under someone else's name), so detection and verification logic get real unit tests against synthetic fixtures, including the real negative case already found in the library. Real end-to-end behavior against actual chart files is validated via `--dry-run` output inspection against a copy of the real library, not mocked.

- **Unit-tested**: ID-suffix detection (`test_chart_rename_detection.py`), `.chart` Name/Artist fuzzy verification at the 85 threshold including the confirmed real mismatch case (`test_chart_content_verification.py`), `.mid` duration-fallback verification at the ±2000ms tolerance against mocked `ffprobe` output (`test_chart_rename_mid_duration.py`), the rename-collision guard (`test_chart_rename_collision.py`), atomic rename + `--dry-run` + resumability + tri-state status (`test_chart_rename_apply.py`), audio-stem ambiguity classification (`test_chart_rename_audio_ambiguity.py`), album-art naming classification (`test_chart_rename_album_art.py`), and the `.sng`-packaged skip guard (`test_chart_rename_sng_guard.py`).
- **Not unit-tested**: real `ffprobe` invocation against real audio/video files — validated via `--dry-run` against a real library sample.
- No CI — local script, run on-demand, matches the rest of the project.

## Boundaries

- **Always**:
  - Verify content match (`.chart` Name/Artist fuzzy match at ≥85, or `.mid` audio-duration fallback at ±2000ms) before renaming `song.ini`/`notes.chart`/`notes.mid`
  - Check for a pre-existing canonical-named file before renaming; if one exists, relocate to `needs_review` rather than overwrite
  - Relocate (never leave ambiguously flagged-in-place) folders that fail verification or the collision guard, into `_needs_review/` at the library root, using the same move-safety contract as `SPEC-duplicate-detection.md` (same-volume/cross-volume detection, destination verification before source removal, manifest logging)
  - Log every rename and every relocation with its reason, so a wrong call is auditable
  - Support `--dry-run` so planned renames/relocations can be reviewed before any file is touched
  - Persist `chart_rename_status` (`confirmed_ok`/`needs_review`) per folder so reruns skip already-resolved folders
  - Also check audio-stem naming per role (the complete reserved set — see Tech Stack) and album-art naming (`album.png`/`.jpg`/`.jpeg`) — a folder is only `confirmed_ok` when the ini/chart check, the audio-stem check, AND the album-art check all pass (see Corrections above)
  - Relocate to `needs_review` — never auto-pick — when a stem role or album art has multiple or conflicting candidate files
  - Skip a folder entirely (no checks, no renames) if it contains a `.sng` file

- **Ask first**:
  - Whether this scan runs automatically at startup (like the video scan) or only on an explicit flag

- **Never**:
  - Never rename `song.ini`/`notes.chart`/`notes.mid` when content verification fails, is inconclusive, or the canonical target already exists
  - Never automatically choose among multiple candidate audio or album-art files for the same role — that is a content-identification decision for the user, not a renaming decision this feature can make reliably (see Corrections above)
  - Never modify `.chart`/`.mid`/`song.ini`/audio/album-art file *contents* — this feature only ever renames or relocates files, never edits or transcodes them
  - Never touch a folder containing a `.sng` file
  - Never delete a file — a `needs_review` folder is relocated intact, exactly as found

## Success Criteria

- [ ] Scanning a copy of the real library detects all 3 known ID-suffixed `.ini`/`.chart`/`.mid` cases from the 2026-07-12 triage
- [ ] `Styx - Mr. Roboto` and `The Strokes - You Only Live Once` (content-mismatched `.chart`/`.mid`) are relocated intact to `_needs_review/`, never renamed
- [ ] `3 Doors Down - Kryptonite`'s `song.ini`/`notes.mid` rename is confirmed correct, AND its audio-stem ambiguity (four candidate guitar files, two candidate rhythm files, two conflicting drum-mixing conventions) AND its album-art naming (`album_827.png`) are both correctly detected — the folder relocates to `_needs_review/` for the audio ambiguity specifically; this folder is no longer expected to end up fully `confirmed_ok` end-to-end without the user resolving the audio ambiguity by hand
- [ ] `Styx - Mr. Roboto`'s and `The Strokes - You Only Live Once`'s album art (`album_822.jpg`, `album_525.jpg`) is also confirmed as part of why those folders relocate (on top of the already-known chart/audio content mismatch) — same generating bug, more file types
- [ ] A synthetic folder containing a `.sng` file is confirmed completely untouched by every check (detection, audio-stem, album-art) — zero renames, zero relocations
- [ ] `--dry-run` touches zero files, verified via before/after folder-listing diff
- [ ] A second run against an already-processed library is a no-op except for genuinely new cases (resumability)
- [ ] Every relocation is logged to a manifest (source path, reason) shared with `SPEC-duplicate-detection.md`'s move mechanics
- [ ] **Deferred to the user**: spot-check a handful of auto-renamed folders load correctly in Clone Hero, including that album art now displays correctly in the track-selection screen

## Open Questions

- **RESOLVED (2026-07-14, before Task 5):** separate opt-in `--scan-chart-names` flag, not folded into the automatic startup `scan_and_fix_video_library` pass. This feature relocates whole folders out of the library (more invasive than the video scan's in-place renames) and is freshly built — opt-in matches the project's safe-defaults preference for new, not-yet-battle-tested behavior, and is consistent with `--enrich-metadata`/`dedupe_report.py`'s own separate-flag conventions. Revisit folding it into the default scan once it's proven reliable against the real library.
- **RESOLVED (2026-07-14, real census before `/build` started Task 3b, per this spec's own gate):** ran a real scan of `M:\_Organized\Songs` (5,130 folders) for the `song` stem role specifically (the single most load-bearing one — a song won't play at all without it). Result: **1,083 folders (~21%) are missing a literal `song.*` file and have only ID-suffixed `song_*.*` candidates** — common, not rare, and squarely worth this feature's scope. Of those, **250 folders (~5% of the whole library, ~23% of the affected ones) have *multiple* `song_*.*` candidates** — genuinely ambiguous (e.g. `.38 Special (WaveGroup) - Hold On Loosely` has four different `song_*.ogg` files) and correctly route to `needs_review` under this spec's design, never auto-picked. The remaining ~833 folders (~16% of the library) have exactly one candidate and are safe to auto-rename. This confirms the three-way classification (ok / single-candidate-rename / multiple-candidates-review) is sized correctly as designed — no architecture change needed, and Task 3b proceeds as speced.
- Whether the album-art bug is *always* co-occurring with the chart/`.ini` ID-suffix bug (same generating cause) or can happen independently — not yet checked; the `song`-role census above didn't cross-reference album art. Low priority since Task 3c's design (separate check, zero-candidates-is-fine) doesn't depend on the answer either way.
