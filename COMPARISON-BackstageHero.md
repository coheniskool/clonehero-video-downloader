# Comparison: BackstageHero vs. clonehero-video-downloader

*Analysis date: 2026-07-17. Source: [jmb988/BackstageHero](https://github.com/jmb988/BackstageHero) @ `5b69ae5` vs. local `clonehero-video-downloader`.*

Both projects solve the same core problem — **auto-download a background video for every Clone Hero song and sync it to the chart by writing `video_start_time` into `song.ini`** — but they've diverged into two different *kinds* of tool:

- **BackstageHero** is a **distribution product**: a packaged, self-updating Windows GUI app aimed at many end users, with a crowdsourced backend. ~2,160 lines across tightly-scoped modules.
- **clonehero-video-downloader** (ours) is a **power-user library-management toolkit**: scriptable, hygiene-focused, spec- and test-driven, built for one expert running it locally. ~3,260 lines of core scripts + a 265-test suite.

Most of the differences below flow from that split in intent.

---

## 1. Architecture at a glance

| Dimension | BackstageHero | Ours |
|---|---|---|
| Interface | customtkinter **GUI** (+ CLI fallback from source) | Interactive **CLI** only |
| Distribution | PyInstaller **.exe**, ffmpeg bundled, self-updating | Run from source; manual pip + ffmpeg + cookies |
| Offset engine | **Custom landmark fingerprinting** in pure numpy | **`audio-offset-finder`** (BBC, MFCC cross-correlation) |
| Candidate choice | **Audio-fingerprint-gated** (verifies the song matches) | **Title/artist string confidence** + spreadsheet override |
| Curated data source | **Community resolver** (FastAPI + SQLite, consensus voting) | **Google Sheet** lookup table (single curator) |
| Persistence | `song.ini` keys (`backstagehero_source`, `_res`) | Per-folder `video_meta.json` |
| Library hygiene | none | **chart-rename, dedupe, metadata enrichment, codec repair** |
| Tests | none visible | **265 pytest tests, spec-driven** |

---

## 2. Where BackstageHero is genuinely better

**1. Fingerprint-gated candidate selection — the single biggest design win.**
`select_video()` searches 5 results, then **fingerprints up to 3 candidates against the chart's own stems** and picks the one whose audio actually matches the song (`VideoDownload.py:434`). Ours picks by *title/artist string similarity* (`calculate_confidence`) and only computes an offset **after** downloading. Their approach structurally eliminates the "downloaded the wrong video" error class that ours is exposed to — a lyric video, cover, or live cut with a matching title passes our gate but fails theirs.

**2. Self-contained offset engine, no dependency hell.**
`audiosync.py` reimplements Shazam-style constellation fingerprinting (spectrogram peaks → paired hashes → vote histogram of time-deltas) in **pure numpy + ffmpeg** — no librosa, numba, or scipy. Our `audio-offset-finder` route drags in that whole chain and forces the painful `numpy>=2,<=2.4` pin documented in our README (numpy 1.26 breaks scipy, 2.5+ breaks numba). Theirs is lighter, faster, and trivially packageable.

**3. Structural quality gates on the offset itself.**
Their `_offset_seconds()` rejects matches on four independent grounds ours can't see:
- **concentration** (votes must pile onto one offset),
- **ambiguity / second-spike** → catches **looped songs** where two offsets tie,
- **drift** → judges early vs. late halves separately to catch a **different cut/edit** that syncs at the start then drifts,
- **plausible lead-in window** (−30s…+90s).

`audio-offset-finder` hands us a single z-score with none of these; a looped-song false lock or an extended-edit video would sail straight through our threshold.

**4. Polished GUI + live manual sync editor.**
`SyncEditor` embeds **libmpv** for a live preview where dragging the slider shifts audio delay in real time (ffplay fallback), mixing all stems so audio doesn't drop out on guitar-only sections. We have nothing comparable — offset correction is "edit `song.ini` by hand in-game."

**5. Packaging + dual self-update.**
`updater.py` updates the app (GitHub releases, SHA-256 verified) **and yt-dlp separately from PyPI daily**. The yt-dlp channel matters enormously — YouTube breaks yt-dlp every few weeks, and their users get the fix within a day without a new release. We require the user to manually keep yt-dlp current.

**6. Community resolver — a real distributed system.**
Chart bytes (`notes.chart`/`.mid`) are hashed to a shared key; confident matches are reported, consensus-voted, curator-approved via a dashboard (with an optional Claude-Haiku pick assistant), Cloudflare-cached, and per-IP rate-capped. A known chart **skips the YouTube search entirely**. Our Google Sheet is the single-curator static equivalent of the same idea.

**7. Bandwidth-/throttle-aware download path.**
Fetches a cheap ~50–70 kbps audio stream *just* for fingerprinting, then **reuses that same extraction info-dict for the video download** — one fewer API round-trip per song, which is exactly what YouTube's rate limiter punishes. Downloads **video-only AVC** and stream-copy remuxes (no re-encode). Plus **adaptive pacing** (`_dl_thread`): clean streaks ease the delay down, a throttle doubles it.

---

## 3. Where ours is genuinely better

**1. A whole library-hygiene suite they don't have at all.**
- `--scan-chart-names`: repairs ID-suffixed `song_2400.ini` / `notes_454.chart` / audio stems / album art, **with content verification** (fuzzy chart Name/Artist match, `.mid` duration-vs-`song_length` check), collision guards, and relocate-to-`_needs_review` with **cross-volume copy verification + JSONL manifest**.
- `--enrich-metadata`: fills blank `year`/`genre`/`charter`/`album` from Chorus Encore.
- `dedupe_report.py`: **acoustic-fingerprint** (AcoustID/Chromaprint `fpcalc`) duplicate detection, keeper scoring by chart completeness, borrow-candidate flagging.
- `generate_library_report`: CSV coverage report.

BackstageHero touches none of this — it only fills in missing videos.

**2. VFR detection + CFR re-encode.**
`probe_frame_rate()` + `reencode_to_cfr()` catch **variable-frame-rate source video**, which causes progressive desync that a single `video_start_time` *cannot* fix. BackstageHero has **no VFR handling** — its fingerprint yields one static offset, and a VFR source would drift with nothing to detect it.

**3. Codec safety net + repair.**
`probe_video_codec()` detects VP9/AV1 WebM that this Clone Hero build can't decode and removes it; the startup scan repairs an **existing** broken library (the run that found 455 pre-existing unplayable WebMs). BSH sidesteps the problem by only ever downloading AVC — cleaner going forward, but it can't *repair* a library that's already broken.

**4. Defensive content verification before destructive ops.**
Fuzzy match + duration checks + collision guards + cross-volume verification + manifests on every relocate. This is materially more careful than anything in BSH's file handling.

**5. Test suite + spec rigor.**
265 pytest tests, `SPEC*.md` per feature, and an **empirically verified** offset sign convention (controlled `-itsoffset` fixture). BSH ships no visible tests — notable given both projects' sign conventions actually agree (both default to `-3000`, both negate the raw offset).

**6. Statistical threshold UX.**
Cochran-formula sample sizing to help pick a confidence threshold interactively — thoughtful for a 5,000+ song library (though arguably obviated if we adopt fingerprint-gating; see below).

---

## 4. Similarities (shared DNA)

Python + yt-dlp + ffmpeg; per-song `video.mp4`; write `video_start_time`; **line-preserving atomic `song.ini` writes** (both use temp-file + `os.replace` and touch only the target key); resumable (skip folders that already have a video); recursive library scan; exclude `crowd`/`preview` stems and **mix the remaining stems** as the sync reference; handle inconsistently-named `song.*` files; a `-3000ms` default offset when no confident match; Phase Shift `//Converted` special-casing (theirs) vs. our chart-source guards; rate-limit / bot-detection awareness.

---

## 5. What to borrow — prioritized

**Tier 1 — highest impact, directly fixes our biggest correctness risk:**

1. **Adopt fingerprint-gated candidate selection.** Search N, fingerprint-probe the top few against the chart stems, and pick the *audio-confirmed* match instead of the best title-string score. This closes the "wrong video downloaded" gap that our title-confidence approach can't. It also largely **obviates the Cochran sampling / interactive-threshold flow** — you no longer need a human to pick a title-match cutoff.

2. **Consider replacing `audio-offset-finder` with their `audiosync.py` fingerprinter.** It kills the librosa/numba/numpy-pin pain entirely and adds the ambiguity/drift/concentration gates we lack. Their sign convention already matches ours, so integration is low-risk. **Keep our VFR detection + CFR re-encode layered on top** — that's the one thing their engine is missing, and it composes cleanly (run VFR repair first, then fingerprint).

**Tier 2 — cheap wins:**

3. **Two-phase bandwidth-aware download + extraction reuse** (`fetch_audio` → reuse `info` dict in `download_video`) to cut API round-trips and reduce throttling.
4. **Duration-plausibility ranking** of candidates before spending downloads (`_chart_duration` vs. result length) — a near-free pre-filter.
5. **Adaptive pacing** for rate limits (ease off on clean streaks, back off on pushback).
6. **yt-dlp auto-update from PyPI** — even as a source tool, a daily "is yt-dlp stale?" check would save breakage.

**Tier 3 — only if this ever goes multi-user:**

7. A GUI + the libmpv manual sync editor.
8. The community-resolver model (our Google Sheet is already the single-curator seed of it).

**Worth flagging the other direction:** BackstageHero would benefit from *our* VFR handling, codec repair, dedupe, metadata enrichment, chart-name repair, and test discipline. The projects are remarkably complementary.

---

## 6. One honest technical nuance

MFCC cross-correlation (ours) vs. landmark fingerprinting (theirs) isn't strictly "worse vs. better." Cross-correlation can be more precise on the *same* recording; landmark fingerprinting is more **robust across different masterings/loudness** — which is exactly the Clone-Hero case (YouTube rip vs. chart stems are the same song, differently mastered). That robustness, plus the structural reject-gates and the zero-heavy-deps footprint, is why their engine is the better fit for *this* problem — not because correlation is bad.
