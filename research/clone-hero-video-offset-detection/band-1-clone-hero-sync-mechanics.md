# Band 1: Clone Hero Sync Mechanics

**Research question**: I am trying to perfect offset detection for videos in Clone Hero. I need to perfectly synchronize the chart to the video so that played notes sync to the played video. Research the best method to determine the offset.

**Focus questions**:
1. How does Clone Hero define and apply offset settings (global audio offset, chart-specific "Offset" in song.ini, video `video_start_time`)?
2. What is the exact relationship between chart note timing, audio offset, and video_start_time in Clone Hero's .chart/.ini format?
3. What calibration tools does Clone Hero provide natively (e.g. built-in calibration screen, audio calibration in settings) and how accurate are they?
4. How do charters currently sync background videos to charts (common workflow in Moonscraper/EOF/Sekai)?
5. What known bugs or quirks exist around video offset/sync in Clone Hero (frame rate mismatches, video codec seek issues, hardware decode delay)?

**Status**: COMPLETE

---

## Findings

### Q1: How does Clone Hero define and apply offset settings?

Clone Hero has **several distinct, non-interchangeable offset mechanisms** that are easy to conflate:

- **`delay` (song.ini)** — a legacy tag for realigning the audio track and the note track. Positive values make the chart start later; negative values make it start sooner. The official wiki explicitly discourages it today: "Nowadays, it exists for legacy purposes. Using it is not recommended and might break the audio alignment." (https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide) [GREY-LIT]
- **`video_start_time` (song.ini)** — the millisecond offset at which the song's background video begins playing, if the song has one. This is the primary mechanism for shifting when the *video* starts relative to the chart/audio. A positive value moves the start point further into the video; a negative value delays the video's appearance. (https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide and https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content) [GREY-LIT]
- **In-game "Offset" (pause menu → Song Options)** — a per-song offset settable live in-game if a song's notes are not synced to the music, distinct from the global audio/video *calibration* lag settings. "Most songs won't require an offset (make sure you calibrate your audio/video lag correctly in the settings menu), but if they do, you can set their offset in the pause menu in Song Options." (https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide) [GREY-LIT]
- **In-game "Video Start Time" (pause menu → Song Settings)** — a live, per-song adjustment for the exact same `video_start_time` value in song.ini, adjustable in 1ms or 100ms increments while the song plays, letting a charter or player tune video sync by eye/ear directly. This writes back to the song.ini field. (https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content) [GREY-LIT]
- **Global calibration settings (Settings → Gameplay → Calibration)** — separate "Audio Offset" and "Video Offset" (display/input latency) values applied at the *hardware/system* level across all songs. Critically, this "Video Offset" is **not the same concept as `video_start_time`** — it shifts the hit window to compensate for display/input latency when judging note hits, not when a song's background video begins. (https://wiki.clonehero.net/books/guides-and-tutorials/page/calibrating-audio-and-video) [GREY-LIT]

A search-result snippet (not independently verified via full fetch) indicated that historically the `Offset` value in `.chart` files and the `delay` property in `.ini` files did not support negative numbers, contributing to why current charting conventions discourage their use in favor of other methods (https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide/revisions/986/changes). [GREY-LIT] [UNVERIFIED — snippet-only, not confirmed by direct fetch]

**Practical implication**: "offset" in Clone Hero is genuinely a multi-layered term. Anyone trying to programmatically detect/correct video sync must target `video_start_time` specifically — not the chart `Offset`/`delay` (which governs notes-vs-audio) and not the calibration "Video Offset" (which governs hit-window-vs-display-latency for gameplay judging, unrelated to background video playback position).

### Q2: Relationship between chart note timing, audio offset, and video_start_time

No official source found that states a single unified formula linking `delay` (song.ini), the `.chart` file's internal `[Song]` section `Offset` field, and `video_start_time`. Based on cross-referencing the song.ini guide and the general `.chart` format documentation, the model is:

- **`.chart` internal `Offset`** (in the `[Song]` section of the .chart file itself, distinct from song.ini's `delay`): per a secondary summary of the GuitarGame_ChartFormats documentation, "If offset is non-zero, the song's tick counter will be initialized with a number less than 0, being -offset" — i.e., it shifts the starting tick position of the chart's internal timeline. **`Resolution`** (typically 192) defines ticks-per-quarter-note, which combined with tempo (`B` events) converts ticks to real time (milliseconds). (Summarized from search snippet referencing https://github.com/TheNathannator/GuitarGame_ChartFormats) [GREY-LIT] [UNVERIFIED — this is a search-engine summary of a GitHub repo landing page, not a direct fetch of the actual chart-format spec document, since the repo's detailed docs live in a `/docs` subfolder or GitHub Pages site that was not successfully retrieved during this research session]
- **`delay` (song.ini)** shifts the chart/note track relative to the audio track (i.e., audio-to-notes sync).
- **`video_start_time` (song.ini)** shifts only the video's playback start point relative to the song's start (audio/notes) — it does not alter the chart or audio timeline at all.

**Conclusion**: video sync in Clone Hero is a **two-stage, decoupled problem**, not a single-offset problem:
1. Sync notes to audio (via `.chart` internal `Offset`, song.ini `delay`, or in-game Song Options offset — charters today generally avoid `delay`/negative `.chart` Offset per current conventions, preferring to bake correct timing directly into the chart's tick/tempo map).
2. Separately sync the video to the audio/notes via `video_start_time`.

There is no evidence of a single value that, once set, guarantees both audio-to-chart and video-to-chart sync simultaneously — each must be measured/tuned independently. This matters directly for the parent research goal: an "offset detection" method must isolate the video-only misalignment (comparing video content timing to audio/chart timing) and solve for `video_start_time` alone, assuming audio-to-chart sync is already correct.

### Q3: Native calibration tools

Clone Hero ships a built-in calibration tool at **Settings → Gameplay → Calibration**. (https://wiki.clonehero.net/books/guides-and-tutorials/page/calibrating-audio-and-video) [GREY-LIT]

Mechanics:
- The tool presents audio and visual cues that the player strums along to over a period of time, records the offset of each individual strum attempt, and averages them into final **Audio Offset** and **Video Offset** values.
- **Accuracy caveat, stated by the wiki itself**: accuracy depends entirely on the player's own rhythmic consistency — "if you find that you are having a wide spread on your tick marks, then you may not find this tool helpful," in which case manual adjustment is recommended instead. This is a hard limitation for anyone wanting a mathematically precise offset: the tool is bounded by human strum-timing precision (typically tens of milliseconds of jitter for an average player), not a signal-level/cross-correlation measurement.
- **Audio Offset**: includes a "Get Hardware Latency" button as a starting reference point, but community guidance says "don't trust it at face value" and to fine-tune by ear afterward (notes early relative to audio → increase offset; notes late → decrease offset). (https://wiki.clonehero.net/books/guides-and-tutorials/page/calibrating-audio-and-video, corroborated by search snippet of the same page's community-guide framing) [GREY-LIT]
- **Video Offset** (calibration setting — display + input latency, NOT `video_start_time`): recommended starting ranges differ substantially by display: ~0-5ms for PC monitors, ~30-100ms+ for TVs (even with Game Mode enabled). Calibration procedure: enable the hit-window display, start at 0ms, strum notes at the strike line, and incrementally increase the offset until hits register near the window's center.

Because this native calibration is a human-in-the-loop, rhythm-based process (not an automated audio/video cross-correlation), its precision is capped by manual play consistency — a fundamental limitation if the goal is a computed, reproducible "perfect" offset rather than a subjectively tuned one. **This tool does not calibrate `video_start_time` at all** — it only produces the global Audio Offset and (hit-window) Video Offset settings, both separate from the per-song background-video alignment problem.

### Q4: Charter workflow for syncing background videos (Moonscraper/EOF/Sekai)

Primary-source detail on the exact charter workflow for background-video sync was limited in this research session — the Clone Hero Wiki's Custom Content page confirms the mechanics but not a step-by-step charter methodology, and time did not permit extracting the video-tutorial content (YouTube: Moonscraper Tutorial V2, Wagsii's Moonscraper Charting Guide) which likely covers this in more procedural detail. What is confirmed from primary/official sources:

- Background videos are placed either in a global `Custom > Video Backgrounds` folder, or inside an individual song folder as a file literally named `video` (with an accepted extension). (https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content) [GREY-LIT]
- Supported codecs: Windows & Mac accept MP4 (x264), .avi, .webm (VP8), .ogv, .mpeg; Linux only accepts .webm (VP8) and .ogv. The wiki/community guidance recommends `.webm` over `.mp4` due to potential problems with MP4 (cross-platform stability/performance). (https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content, corroborated by search snippet) [GREY-LIT]
- The practical, game-supported workflow for tuning sync is: start the song in-game, pause, open Song Settings, select **Video Start Time**, and nudge it in 1ms or 100ms increments while watching the video against the chart/audio, then save. This directly edits `video_start_time` in song.ini. (https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content) [GREY-LIT]
- No official source in this research session described charters using an external, more rigorous method (e.g., aligning waveforms or known visual sync markers/audio "flash-frame" markers in a video editor before setting `video_start_time`) — this is a plausible community practice but is [UNVERIFIED] absent a direct source. If pursuing this further, the actual Moonscraper/EOF video tutorials, the Clone Hero Discord, and charting community forums (not covered by official wiki pages) would need to be consulted directly.

### Q5: Known bugs/quirks around video offset/sync

Clone Hero's official release changelogs document several concrete, versioned fixes for video/audio sync bugs, confirming that video sync issues have been a recurring engineering problem in the engine itself (not just a user-calibration issue):

- **v1.1.0.6085-final**: "Fixed video background sync when unpausing." — indicates a specific bug where resuming from pause could desync the background video from the chart/audio. (https://github.com/clonehero-game/releases/releases) [GREY-LIT]
- **v1.1.0.6085-final**: "Fixed background load order for global and song-specific media." — a load-order bug that could cause the wrong video/background asset priority. (https://github.com/clonehero-game/releases/releases) [GREY-LIT]
- **v1.1.0.6085-final**: "Fixed audio and gameplay desync caused by rounding errors." — a general timing-precision bug (likely floating-point/tick rounding) causing audio and gameplay (and by extension anything timed off gameplay, including video) to drift out of sync. (https://github.com/clonehero-game/releases/releases) [GREY-LIT]
- **v1.1.0.6085-final**: "Fixed audio desync when pausing in certain cases." (https://github.com/clonehero-game/releases/releases) [GREY-LIT]
- **v1.1.0.6085-final**: "Added audio stall detection and correction logic to help resolve some audio issues at runtime." — implies the engine has runtime auto-correction logic for audio stalls, which is relevant because any such runtime correction would shift audio timing independent of the video's playback clock, a potential source of drift between video and audio/chart even after correct calibration. (https://github.com/clonehero-game/releases/releases) [GREY-LIT]
- **v0.23.2 ("Tons of bug fixes")**: "Fix issue where global video backgrounds would not loop." — a looping bug specific to global (non-song-specific) video backgrounds, not the per-song sync case, but still evidence of video-background subsystem fragility. (https://clonehero.net/releases/v0.23.2/) [GREY-LIT]

No official source found in this session specifically documenting frame-rate-mismatch bugs, codec-specific seek-accuracy issues, or hardware-decode-delay quirks by name — these remain [UNVERIFIED] as named/tracked issues, though the MP4-vs-WebM codec guidance (Q4) and the "audio stall detection" changelog entry are circumstantial evidence that decode/seek/stall behavior differences between codecs and platforms are a known enough class of problem that the wiki proactively steers users toward WebM and the engine has added runtime stall-correction logic.

**Practical implication for offset detection**: because the engine itself has needed multiple point-fixes for pause/unpause desync and rounding-error desync, any offset-detection methodology should assume video-to-audio drift can be introduced by engine runtime behavior (pausing, stalls) in addition to a static `video_start_time` miscalibration — a single fixed millisecond offset computed once may not perfectly hold across a session if pause/unpause is involved, per the engine's own bug history (though the specific unpause-desync bug cited here was fixed in v1.1.0.6085-final, so this risk is version-dependent).

---

## Sources

- https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide — [GREY-LIT] official Clone Hero wiki, song.ini field reference (delay, video_start_time, in-game Offset)
- https://wiki.clonehero.net/books/guides-and-tutorials/page/calibrating-audio-and-video — [GREY-LIT] official Clone Hero wiki, native calibration tool walkthrough (Audio Offset, Video/hit-window Offset)
- https://wiki.clonehero.net/books/guides-and-tutorials/page/custom-content — [GREY-LIT] official Clone Hero wiki, background video format/codec requirements and video_start_time in-game adjustment workflow
- https://wiki.clonehero.net/books/clone-hero-manual/page/common-issues — [GREY-LIT] official Clone Hero wiki, common issues page (limited direct video-sync-bug content found)
- https://github.com/clonehero-game/releases/releases — [GREY-LIT] official Clone Hero GitHub releases changelog; source for v1.1.0.6085-final video/audio desync fixes
- https://clonehero.net/releases/v0.23.2/ — [GREY-LIT] official Clone Hero release notes; source for global video background loop fix
- https://github.com/TheNathannator/GuitarGame_ChartFormats — [GREY-LIT] community-maintained chart format documentation repo; landing page only fetched (detailed .chart Offset/Resolution docs live in an unretrieved subpage), so `.chart` `[Song]` `Offset`/`Resolution` semantics here are [UNVERIFIED] beyond a search-engine summary
- https://wiki.clonehero.net/books/guides-and-tutorials/page/songini-guide/revisions/986/changes — [GREY-LIT] wiki revision history; referenced only via search snippet (negative-number support claim), not independently fetched — [UNVERIFIED]

## Gaps / Suggested follow-up for other bands

- Detailed `.chart` `[Song]` section `Offset`/`Resolution` tick-to-millisecond formula was not directly confirmed from a primary spec document (only a search-engine summary of a GitHub repo landing page). A direct fetch of the GuitarGame_ChartFormats GitHub Pages site or its `/docs` folder would close this gap.
- No primary-source charter workflow (Moonscraper/EOF/Sekai step-by-step) for video sync was found; the relevant YouTube tutorials (Moonscraper Tutorial V2, Wagsii's Moonscraper Charting Guide) were identified but not transcribed/analyzed in this session.
- No named/tracked bug reports specifically for frame-rate mismatch, codec seek accuracy, or hardware decode delay were found — only circumstantial/adjacent evidence (codec guidance, audio stall-correction changelog entry).

Status: COMPLETE
