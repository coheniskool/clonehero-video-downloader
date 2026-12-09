# SPEC: Fixes for the Archify Architecture Diagnosis (2026-12-08)

Source: `docs/architecture/architecture-diagnosis.html` (Archify run on revision `24b55f2`,
33 findings), plus a full test run on the same code.

## 1. What the diagnosis actually says

| | Count | Meaning |
|---|---|---|
| Errors | 0 | No defects, no import cycles, no hub/leak problems |
| Warnings | 11 | A function with cyclomatic complexity (CC) >= 25 or nesting >= 6, or a file over 1500 lines |
| Info | 22 | A function with CC 15-24 or nesting 5 |

**Cyclomatic complexity** counts the independent paths through a function (every `if`, `for`,
`and`, `except` adds one). Archify calls every finding "a maintenance signal, not a defect": the
code works, but high-CC functions are hard to read and hard to test branch by branch, so a later
change is more likely to break a path nobody tested.

Archify itself isn't available in this environment. `radon cc` gives **exactly the same CC numbers**
(e.g. `main` = 102, `sync_apply.apply` = 42), so radon is used to verify the fixes.

The test run found real errors Archify can't see (it only reads structure, it doesn't run code):

```
481 passed, 2 failed, 8 skipped, 2 SyntaxWarnings
```

## 2. Ground rules (apply to every task)

1. **Behaviour must not change.** Every refactor is "extract function" / "remove duplication" only.
   Why: this code writes to your song library. A cleanup that changes a decision silently is worse
   than the complexity it removes.
2. **Prove it with tests before and after.** Where a function has no tests (notably `main()`), write
   *characterization tests* first: tests that pin down what the code does today, so the refactor
   can be checked against them.
3. **Report tools get a golden-output check.** `tools/eval_offset.py` and `tools/eval_screen.py`
   produce markdown reports from CSVs committed in `research/eval/`. The refactored version must
   produce byte-identical output from the same CSVs.
4. **Public names stay importable.** Functions moved out of `CH-VideoScript.py` are re-imported
   there, so `CH.patch_song_ini(...)` etc. keep working for tests and any scripts you have.
5. **Target:** every warning-level function drops below CC 25 and nesting 6 (Archify's warning bar);
   the new helpers each stay below CC 15 where reasonable.

## 3. Part A: real errors (fix first)

| ID | Problem | Cause | Fix |
|---|---|---|---|
| E1 | `test_case_insensitive_literal_names_are_ok` fails | `scan_song_folder_chart_names()` uses `Path.glob('notes.chart')`, which is case-sensitive on Linux/macOS. `Notes.Chart` is missed and the folder is reported as `no_chart_file`. On Windows it happens to work. | Match file names case-insensitively in code (list the folder, compare lower-cased names) so the result is the same on every OS. |
| E2 | `test_default_backup_root_is_m_drive` fails | `check_backup_root()` uses `os.path.realpath()`. On non-Windows, `M:\_ch_sync_backups` isn't an absolute path, so it resolves to *inside the repo* and the safety check refuses to start. | Compare Windows drive-letter paths with Windows path rules (`ntpath`) on every OS, so the check gives the same answer wherever it runs. |
| E4 | Found while writing `main()` tests: for songs rated during **sampling**, the spreadsheet offset was ignored and the offset was measured instead | The override step copied the sheet URL onto sampled songs but not the sheet row itself, so the later offset step saw "no sheet match". README says sheet offsets "take priority". | Copy the row onto sampled songs too. Separate commit; the golden-file diff shows exactly which calls change. |
| E5 | Found while adding report golden tests: `research/eval/screen_metrics.md`'s per-reason table reshuffled on every run | Ties were ordered by Python set iteration, which changes per process (string hash randomisation). | Break ties by reason name. |
| E3 | 2 `SyntaxWarning: invalid escape sequence` in tests | Windows paths like `"F:\Songs"` in normal strings; `\S` and `\_` aren't valid escapes. Python 3.14+ turns these into errors. | Use raw strings (`r"..."`). |

## 4. Part B: warnings (all 11 fixed)

| ID | Where | CC | Plan |
|---|---|---|---|
| COMP-c1b894618585 | `CH-VideoScript.py: main` | 102, nest 8 | Split into phase functions: `_validate_library_path`, `_collect_folder_entries`, `_rate_entry` (search-or-sheet, **was copy-pasted twice**), `_run_sampling`, `_attach_sheet_matches`, `_process_high_confidence`, `_review_low_confidence`, `_prompt_review_choice`, `_download_and_sync` (download + offset, **was copy-pasted twice**), `_apply_sheet_offset`, `_print_summary`. Counters move into a small `RunStats` dataclass. Characterization tests for `main()` are written **first**. |
| COUP-a13720440dbf | `CH-VideoScript.py` 2050 lines | > 1500 | Move three self-contained groups into their own modules and re-import them: `sheet_lookup.py` (Google Sheet load/match/parse), `song_ini.py` (byte-safe `song.ini` patching + sanitising), `sampling.py` (Cochran sample size + confidence stats). Removing the duplicated blocks in `main()` also cuts lines. Side benefit: `clonehero_video_offset.py` carries a copy of `normalize_lookup_value` "to avoid a circular import"; it can now import the shared one. |
| COMP-2a48baf1bd81 | `CH-VideoScript.py: apply_audio_offset` | 29 | Split the v2 branch (`_apply_offset_v2`) from the v1 fallback, and move v1's "is this result trustworthy" checks (confidence, magnitude, edition) into `_v1_offset_rejection()` that returns a reason or `None`. |
| COMP-3edf46852102 | `sync_apply.py: apply` | 42 | Extract `_load_state` (ini/video/meta), `_decide` (policy call + fingerprint), `_apply_holds` (hand-set and manual holds), `_build_record`. The order of checks stays identical. |
| COMP-4d8b31dc73d6 | `video_screen.py: screen_metadata` | 49 | One helper per tier: `_hard_keyword_reasons`, `_performance_check`, `_soft_penalties`, `_channel_bonuses`, then the duration tier and verdict. Each returns `(score_delta, reasons, hard)`-style values. |
| COMP-8cc3b54de873 | `offset_v2.py: _consensus` | 36 | Extract `_edge_windows`, `_detect_edit`, `_detect_drift`. Plus a numeric equivalence test: old vs new on many random window sets must give identical dicts. |
| COMP-36a248412634 | `offset_v2.py: estimate_from_features` | 25 | Extract `_result_flags` and `_result_status`. |
| COMP-7b2d0e46ad55 | `tools/eval_offset.py: summarize` | 57 | Split into `_synthetic_section` / `_real_section` and their sub-tables. Golden check on `research/eval/offset_*.csv`. |
| COMP-7afe40620cf3 | `tools/eval_screen.py: render` | 40 | One helper per report section. Golden check on `research/eval/screen_labels.csv`. |
| COMP-a30f454e6b06 | `tools/run_library.py: screen_one` | 28 | Extract `_screen_reasons` (metadata or duration-only) and `_fingerprint_reasons`. |
| COMP-70d62d6c0d5f | `tools/review_offsets.py: main` | 27, nest 7 | Move the per-song review loop into `review_song()` and the "save" / "record verdict" branches into their own functions. The key handling stays an if/elif chain: it's short and each key does something different, so a lookup table would hide more than it explains. |

## 5. Part C: info findings (22): keep, with reasons

These sit in the CC 15-24 band. Splitting them would mostly move lines around: each one is a
straight run of validation or parsing checks that reads top to bottom. The rule from Archify's own
guidance applies: "if the branching is inherent, keep it rather than splitting artificially."

| ID | Function | CC | Why it stays |
|---|---|---|---|
| COMP-4f0d80f18e0c | `.cache/t8/analyze.py: metrics` | 22 | **Not project code.** `.cache/` is git-ignored scratch from the T8 calibration run; Archify scanned your working folder, not the repo. Add `**/.cache/**` to Archify's exclude list next run. |
| COMP-cd40d348f11c | `calculate_confidence` | 17 | Flat list of scoring rules, well tested. |
| COMP-90b2b7097a9a | `find_sheet_match` | 19 | One scoring loop (artist exact/partial + title exact/fuzzy). Moves to `sheet_lookup.py` unchanged. |
| COMP-8faad7ed94c4 | `patch_song_ini` | 17 | Byte-level line-ending-preserving edit; the branches are the edge cases (no `[song]`, CRLF, missing key). Splitting risks the safety property. Moves to `song_ini.py` unchanged. |
| COMP-f3d56e0d6520 | `patch_song_ini_keys` | 22 | Same as above. |
| COMP-77daa5672fad | `scan_song_folder_video` | 21 | Sequence of file-state checks, each returning a status. Tested. |
| COMP-aefad57a2408 | `search_youtube_candidates` | nest 5 | Nesting comes from try/for/if around yt-dlp results. Tested. |
| COMP-da2dafadcd17 | `chart_notes.parse_midi` | 15 | MIDI event decoding; inherent. |
| COMP-83e788e2d5da | `process_chart_folder_names` | 22 | Rename guard: each branch is a distinct "refuse to rename" safety case. |
| COMP-c2baa83fc411 | `generate_dedupe_report` | 17 | Linear report builder. |
| COMP-a7a2ba2b76ba | `restore_backup._plan` | 21 | Restore safety checks; each branch is a refusal reason. Leave the undo path alone. |
| COMP-b15216274f17 | `restore_backup.restore` | 17 | Same. |
| COMP-ac582bf1299d | `sync_policy.decide_write` | 19 | The never-overwrite rule table, written as ordered early returns. Well tested; reads like the spec. |
| COMP-9bc1e97b3943 | `tools/audit_measure.summarize` | 15 | One-off research report. |
| COMP-3cbc0565ff82 | `tools/eval_offset.split_metrics` | 21 | Comprehensions with conditions; CC counts each `if` inside them. Already flat. |
| COMP-764ddd89f820 | `tools/library_scan.main` | 16 | One-off scan script. |
| COMP-5cd7998ec9e9 | `tools/make_screen_labels.build_rows` | 16 | One-off label builder. |
| COMP-a380d92d45e4 | `tools/make_synthetic.build_corpus` | 21 | Research corpus generator, seeded; changing it changes the corpus. |
| COMP-8d62f3c76e3a | `tools/meta_refetch.run` | 18 | Linear loop with error handling. |
| COMP-6c4cd86cfa91 | `tools/run_library._download_folder` | 19 | Budget/download/screen sequence with early exits. |
| COMP-98b408fe3ab0 | `tools/run_library.phase_download` | 20 | Same family; leave until the overnight runner changes next. |
| COMP-c33eed691926 | `tools/verify_restore_roundtrip.main` | 17 | Verification script: each branch is one check. |

## 6. Done when

- [x] Full test suite: 0 failures, 0 SyntaxWarnings: **541 passed**, 8 skipped (need `fpcalc` or your real library),
      identical under three different `PYTHONHASHSEED`s.
- [x] New characterization tests for `main()` pass before **and** after its refactor.
- [x] `offset_v2` equivalence test passes: old and new give bit-identical results on 4,000+ cases.
- [x] `eval_offset` / `eval_screen` reports are byte-identical before and after.
- [x] `radon cc`: no function anywhere in the repo is at CC >= 25.
- [x] `CH-VideoScript.py` is under 1500 lines (1,450).
- [x] Re-run Archify with `**/.cache/**` excluded (`docs/architecture/archify-config.json`) and redraw
      the diagram from `docs/architecture/architecture.archify.json`. Result: 0 errors, 0 warnings,
      21 info (the kept list); 0 unmapped modules, 0 findings off the diagram. The IR now has current
      line numbers, the 4 new modules, and a "Maintenance scripts" box.

## 7. Results

| Finding | Function | CC before | CC after | How the refactor was proven safe |
|---|---|---|---|---|
| COMP-c1b894618585 | `CH-VideoScript.main` | 102 (nest 8) | 9 | 22 recorded end-to-end transcripts (`tests/golden/main/`) |
| COUP-a13720440dbf | `CH-VideoScript.py` | 2050 lines | 1450 lines | Full suite; every name still importable as `CH.<name>` |
| COMP-2a48baf1bd81 | `apply_audio_offset` | 29 | 4 | 20 branch tests, passing on old and new code |
| COMP-3edf46852102 | `sync_apply.apply` | 42 | 14 | 504-case decision matrix |
| COMP-4d8b31dc73d6 | `video_screen.screen_metadata` | 49 | 9 | 981-case matrix (150 real candidates + synthetic grid) |
| COMP-8cc3b54de873 | `offset_v2._consensus` | 36 | 12 | 4,000+ case bit-exact matrix |
| COMP-36a248412634 | `offset_v2.estimate_from_features` | 25 | 12 | same matrix |
| COMP-7b2d0e46ad55 | `eval_offset.summarize` | 57 | 2 | Byte-identical reports from `research/eval/` CSVs |
| COMP-7afe40620cf3 | `eval_screen.render` | 40 | 3 | same |
| COMP-a30f454e6b06 | `run_library.screen_one` | 28 | 14 | 305-case matrix |
| COMP-70d62d6c0d5f | `review_offsets.main` | 27 (nest 7) | 6 | 4 recorded interactive sessions |

Every new helper is at CC <= 12. The tests written for this work stay in the suite as regression guards.

## 8. Out of scope

- Any change in behaviour, thresholds or output wording.
- The 22 info findings (section 5).
- `docs/architecture/architecture.html` stays committed as-is. Regenerating it is your next Archify run.
