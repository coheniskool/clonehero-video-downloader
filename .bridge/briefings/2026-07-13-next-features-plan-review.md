# Bridge Briefing — 2026-07-13

**Proposal**: Combined implementation plan (`tasks/plan-next-features.md`) for three features in `clonehero-video-downloader`: `SPEC-chart-rename.md` (verify-then-rename ID-suffixed chart files), `SPEC-chorus-metadata.md` (blank-only `song.ini` field fill from the Chorus Encore chart database), and `SPEC-duplicate-detection.md` (fuzzy-group + fingerprint-confirm + score + relocate duplicate song folders).
**Mode**: Quick (individual assessments only, no discussion rounds — effort profile file was missing, defaulted to `standard`)
**Verdict**: **ENGAGE WITH CAUTION** (5/5 officers independently reached this verdict — unanimous, not a split vote)

## Research Performed As Part Of This Briefing

Before convening the panel, the Chorus Encore API surface (an open question in both `SPEC-duplicate-detection.md` and `SPEC-chorus-metadata.md`) was investigated live, via real browser automation against `enchor.us` rather than just re-reading documentation:

- **The `Paturages/chorus` GitHub README's documented API host, `chorus.fightthe.pw`, is confirmed dead** — `GET /api/count` against it returns HTTP 404 today. The README describes a version of this project that no longer matches production.
- **The live site (`enchor.us`, "Chorus Encore") is now a compiled Angular SPA.** Its real backend was located via the browser's Performance Resource Timing API (not visible through simple network-request logging) at **`https://api.enchor.us/search`**.
- **The exact request method/payload/response schema was NOT captured.** Two independent interception attempts — monkey-patching `window.fetch`, then `XMLHttpRequest.prototype.send` — both silently failed to capture the actual call. Most likely explanation: Angular's HTTP transport binds its reference at app bootstrap, before any post-load patch can intercept it. This is a real unresolved gap, not a confirmed-safe unknown — flagged as a finding below (B-004), since the officers disagreed on how much that failure itself should worry us.
- **The live Advanced Search UI is far richer than the README describes**: Name/Artist/Album/Genre/Year/Charter (each with Exact/Exclude toggles), Length/Intensity/Avg-NPS/Max-NPS ranges, a Year range, a Modified-After date filter, Hash/Track-Hash lookup, and boolean flags for Forced/Open/Tap Notes, Solo Sections, Lyrics, Vocals, Chart Issues, Video Background, Modchart, Roll Lanes, 2x Kick.
- **No album-art field or control exists anywhere in the live search/filter UI.** This is real evidence — not just "undocumented" — that Chorus Encore likely does not track album art as queryable data at all.
- **An actively-maintained open-source desktop client, "Bridge" ([github.com/Geomitron/Bridge](https://github.com/Geomitron/Bridge)), talks to this exact backend** for bulk search/download. All five officers independently converged on the same recommendation: read Bridge's source for the real request/response schema instead of continuing to reverse-engineer it via browser automation.

## Officer Assessments

| Officer | Score | Confidence | Verdict |
|---------|-------|------------|---------|
| Chief Engineer | 68 | 0.72 | ENGAGE WITH CAUTION |
| Science Officer | 64 | 0.75 | ENGAGE WITH CAUTION |
| Tactical Officer | 72 | 0.72 | ENGAGE WITH CAUTION |
| Operations Officer | 66 | 0.70 | ENGAGE WITH CAUTION |
| Communications Officer | 57 | 0.85 | ENGAGE WITH CAUTION |

No officer voted ALL STOP or ENGAGE outright — full agreement that the plan is soundly shaped but not yet safe to hand to `/build` as written.

## Findings

| ID | Concern | Sev | Officer(s) | Action |
|----|---------|-----|------------|--------|
| B-001 | `chorus_client.py` is a blocking gate for two specs, built against an API whose schema was never actually captured this session — should be built from Bridge's real source, not a guess | S1 | CE, SO, OO | Before Task 6: read `Bridge`'s (Geomitron) request/response code for the real schema; only fall back to more browser interception, time-boxed, if Bridge's source doesn't cover it |
| B-002 | The `needs_review`-exclusion safeguard (dedupe must never pick an unverified folder as keeper) is written into the plan as a "soft dependency," but its actual severity is a hard data-integrity gate — and it needs a third state, not two | S1 | CE, TO | Make it a tri-state in `video_meta.json`/scoring: `confirmed_ok` / `needs_review` / `not_yet_scanned` — a folder chart-rename hasn't reached yet must be excluded from keeper eligibility exactly like a flagged one, or the Mr. Roboto failure mode reopens through an "unscanned" loophole |
| B-003 | Chorus-sourced strings (genre/charter/album) get spliced into `song.ini` via regex substitution with no sanitization step — embedded brackets, comment markers, newlines, or bad encoding could corrupt the file or desync subsequent keys | S1 | TO | Add a strict allow-list sanitizer (strip control chars/newlines/brackets, cap length, validate encoding) on every Chorus field before it reaches the ini-patch regex path |
| B-004 | Duplicate-detection's folder move to `_duplicates_review` assumes same-volume atomicity; a cross-volume move (library and review folder on different drives) typically falls back to copy-then-delete, and an interruption mid-copy risks real, permanent data loss in an "irreplaceable" library | S1 | TO, OO (manifest angle) | Detect same-volume vs. cross-volume moves explicitly; for cross-volume, verify destination completeness (size/count/checksum) before removing anything from source; log every move to a manifest (source, dest, score, reason) the user can review or replay |
| B-005 | `SPEC-chorus-metadata.md` has no per-song logging/reporting convention — unlike its two sibling specs, which both commit to auditable per-item logs and aggregate summaries, this one only says "skip silently" on failure | S1 | CO (verified against actual spec text) | Commit metadata-enrichment to the same per-item-reason-log + aggregate-summary contract chart-rename and dedupe already have, before Task 8 implementation |
| B-006 | Two UX-defining questions `SPEC-chart-rename.md` itself flagged for resolution "at /plan" (the `needs_review` surfacing mechanism, and the fuzzy-match/duration thresholds) were not actually resolved by the planning pass that was supposed to close them | S1 | CO | Resolve both explicitly as plan-level decisions with stated rationale, not left as implementer-time judgment calls at Task 5/9 |
| B-007 | Chart-rename's rename-collision case is unaddressed: if the canonical target filename already exists alongside an ID-suffixed file, a blind rename could silently overwrite it | S2 | TO | Add an explicit pre-rename existence check that refuses and flags `needs_review` rather than clobbers |
| B-008 | `chorus_client.py` being built against a reverse-engineered, unversioned endpoint (confirmed-dead predecessor, no documented SLA/rate limits, and an unresolved "why did interception fail" question) means schema drift or silent field changes won't announce themselves | S2 | TO, SO | Defensive parsing (explicit shape/type validation per field, never assumed-present), short timeouts, conservative per-request delay/backoff, cache negative/error results in existing per-folder JSON so reruns don't re-hit the network |
| B-009 | Dedupe's scope (fingerprinting + scoring + borrow-candidate flagging) isn't grounded in a measured baseline — how many actual duplicate groups exist in this library is unknown, unlike chart-rename's empirical 3-of-7 hand-audit | S2 | SO | Get a real duplicate-count estimate (even a quick fuzzy-match-only pass, no fingerprinting yet) before committing to the full pipeline's scope |
| B-010 | Chorus's own advertised Hash/Track-Hash lookup fields are an unexplored alternative (or supplement) to local Chromaprint fingerprinting for duplicate confirmation — potentially eliminating a new external binary dependency | S2 | SO | Evaluate whether Chorus-side hash data can substitute for or reduce reliance on `fpcalc` before locking in the dependency |
| B-011 | Verify-before-rename and metadata-fill both operate library-wide (5,131 songs); if either surfaces per-file interactive confirmation at that scale it's an unsustainable operational burden for a solo user, and an interrupted mid-run pass must not double-process or lose track of progress | S2 | OO | Batch-report-then-single-confirm pattern (not per-file prompts) + resumability already planned via `video_meta.json`, confirmed sized for library scale |
| B-012 | Three features will produce three incompatible vocabularies for "this needs your attention" (`needs_review` + file left in place; `keeper`/`loser`/`borrow-candidate` + physical relocation; silent skip with no status at all) with no cross-feature glossary | S2 | CO | Fold into a short "which tool did what, and what do I do about each outcome" section, drafted before Tracks B/C start rather than left to Task 15 |
| B-013 | `dedupe_report.py` as a second, separate entry point vs. two new flags on the existing `CH-VideoScript.py` has no stated rationale in any spec — a returning user who only remembers the main script won't discover it exists | S2 | CO | State the reason explicitly (if there is a real technical one, e.g. `fpcalc` isolation) or fold it into the main CLI for discoverability |
| B-014 | No trusted-source/checksum guidance for the new `fpcalc` (Chromaprint) binary dependency | S3 | TO | One line in the spec naming the official AcoustID/Chromaprint release as the trusted source |
| B-015 | Unicode/encoding assumptions for Chorus-returned strings (accented artist/album names) aren't reconciled with the existing byte-preserving edit's encoding guarantees | S3 | TO | Confirm UTF-8 handling end-to-end before Task 7 ships |
| B-016 | No shared `--dry-run`/live convention enforced consistently across all three CLI surfaces | S3 | OO | Low cost, low risk — worth a shared helper but not a blocker |
| B-017 | Running Tracks B and C fully in parallel (per the plan) may exceed a solo maintainer's actual attention budget even though there's no code dependency between them | S3 | OO | Consider sequencing dedupe after metadata-enrichment is confirmed stable, rather than parallelizing just because nothing code-level blocks it |
| B-018 | Album-art enrichment (part of the user's original idea) has a clean empirical answer now (no field exists in the live UI) but both specs still list it as an open question to "resolve at /plan" | S3 | SO | State plainly in `SPEC-chorus-metadata.md` that album art is out of scope for v1, with the evidence, rather than carrying it forward as unresolved |

## Must-Fix Checklist
> S1 items — no S0/blocking findings were raised by any officer, but these five should be resolved before `/build` starts on the gated tracks.

- [ ] B-001: Read Bridge's (Geomitron) source for the real `api.enchor.us` request/response schema before writing `chorus_client.py`
- [ ] B-002: Make the `needs_review` exclusion a tri-state hard gate (`confirmed_ok`/`needs_review`/`not_yet_scanned`), not a "soft dependency"
- [ ] B-003: Sanitize every Chorus-sourced field before it touches the `song.ini` regex-substitution path
- [ ] B-004: Resolve cross-volume vs. same-volume move semantics for `_duplicates_review`, with destination verification before source removal, plus a move manifest/log
- [ ] B-005: Give `SPEC-chorus-metadata.md` the same per-item logging + aggregate summary contract its sibling specs already have
- [ ] B-006: Actually resolve (don't re-defer) the `needs_review` surfacing mechanism and the fuzzy-match/duration thresholds `SPEC-chart-rename.md` flagged for `/plan`

## Recommendations

1. **Chart-rename can proceed largely as planned** — it's the most self-contained spec, has no dependency on the unresolved API question, and already has the strongest verify-before-act design of the three. Two officers (Science, Operations) independently suggested shipping it now rather than waiting on the other two tracks.
2. **Do not start `chorus_client.py` (Task 6) against a guessed schema.** All three officers who raised it converged on the same fix: read Bridge's source first. This is a cheap, bounded action that removes the single biggest shared risk in the plan.
3. **Duplicate-detection's move-to-review-folder step needs a data-loss safeguard before any real-library file touches happen** — the cross-volume atomicity gap (B-004) is the highest-consequence single finding across all five officers, on an explicitly "irreplaceable" personal library.
4. **Close the two specs' own self-identified open items** (B-002, B-006) as part of finishing the plan, not during implementation — both chart-rename and the combined plan explicitly said these would be resolved "at /plan," and this briefing is the first point at which they could have been.
5. **Say album art is dead now** (B-018) — the evidence is clean and further hedging just invites re-litigating a settled question later.

## Dissenting Views

No officer dissented on the overall verdict — this was a clean 5-0 ENGAGE WITH CAUTION. The Communications Officer's score (57) ran meaningfully lower than the others despite the highest stated confidence (0.85); its concerns were UX/documentation-contract gaps rather than correctness or data-loss risk, so treat it as a stricter bar on *readiness to hand to a user*, not disagreement about the plan's technical soundness.
