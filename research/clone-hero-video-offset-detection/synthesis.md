# Long-Range Sensor Sweep: Perfect Offset Detection for Videos in Clone Hero

**Date**: 2026-07-11
**Bands deployed**: 3
**Bands completed**: 3/3
**Total sources**: ~22 (Band 1: ~7 — CH wiki pages on delay/song.ini/.chart Offset/video_start_time/Calibration settings, CH changelogs, codec support docs; Band 2: ~9 — BBC audio-offset-finder, Jank8/Audio-Desync-Finder, scipy.signal.correlate, a multi-camera sync-tool benchmark writeup, osu! Offset Wizard, StepMania Calibrate Audio Sync, ITG "9ms bias" folklore, Rhythm Quest/DDRKirby(ISQ) devlog, ffmpeg blackdetect/blackframe/freezedetect docs; Band 3: ~6, with one devlog overlapping Band 2 — YARG docs/repo, Phase Shift precedent, HandBrake, TimeBolt, DAW loopback/RTL-test methodology, and a confirmed absence-of-evidence search for CH-specific community tooling)

## Executive Summary

Clone Hero treats "sync the chart to the video" as two decoupled problems — notes-to-audio offset (`delay`/.chart `Offset`) and video-to-audio offset (`video_start_time` in song.ini) — and provides no built-in algorithmic way to compute either; both are set by manual trial-and-error via in-game nudge interfaces. The technically superior method, confirmed independently across the AV-latency and community-practice research, is to sidestep manual tuning entirely by extracting the video's own audio track and running audio-domain cross-correlation (e.g., BBC's `audio-offset-finder` or `Jank8/Audio-Desync-Finder`) against the chart's reference backing track — this reaches sub-millisecond-to-~10ms precision, far finer than any frame-based or tap-test method, and the resulting offset in milliseconds maps directly onto `video_start_time`. Two practical pitfalls sit upstream of the math: variable-frame-rate source video causes cumulative drift no static offset can fix (requires CFR re-encoding first), and results must be validated inside Clone Hero's actual decoder rather than an external player. No CH-specific community tool implementing this pipeline was found — it appears to be a gap the user would need to assemble themselves from general-purpose audio-correlation tools plus ffmpeg.

## Key Findings

1. Clone Hero has at least five distinct, non-interchangeable offset/timing mechanisms, and only one of them (`video_start_time` in song.ini) controls background-video-to-audio alignment. [HIGH]
2. The in-game "Audio Offset"/"Video Offset" calibration under Settings > Gameplay is a system-latency calibration for hit-window judging, not a per-song video sync tool — conflating the two is a likely and consequential source of user error. [HIGH]
3. No official or community-documented algorithmic method exists for computing `video_start_time`; the standard practice (Clone Hero and its predecessor Phase Shift alike) is manual nudge-and-playtest via the pause-menu Video Start Time control. [HIGH]
4. Audio-domain cross-correlation (FFT-based, optionally refined with parabolic/Gaussian sub-sample interpolation) is the dominant, well-validated engineering technique for computing time offset between two audio signals, with mature open-source implementations (BBC audio-offset-finder, Jank8/Audio-Desync-Finder) directly applicable to extracting a video's embedded audio and comparing it to a chart's reference track. [HIGH]
5. Audio-based alignment is measurably more precise than any video-frame-anchored technique (clapperboard, flash-frame, ffmpeg blackdetect/freezedetect) — audio correlation reaches sub-millisecond-to-~10ms precision versus a frame-period floor of tens of milliseconds (e.g., ±16.7ms at 30fps) for frame-based methods, and frame methods additionally require an embedded sync marker that unmarked gameplay video won't have. [HIGH]
6. Manual tap-test / ear-eye calibration (the CH native tool, osu! Offset Wizard, StepMania's calibration screen) is explicitly critiqued in rhythm-game engineering discussion as conflating audio, visual, and input latency into one inseparable number, and is flagged as unreliable for players with inconsistent rhythm — an argument favoring algorithmic audio correlation whenever a clean audio-vs-audio comparison is possible, as it is here. [MEDIUM]
7. Variable Frame Rate (VFR) source video — common from phone recordings, Zoom, and screen captures — causes progressive, cumulative desync that a single static `video_start_time` value structurally cannot correct, because it only fixes a start point, not a growing drift; the video must be re-encoded to Constant Frame Rate (CFR) before offset calibration is attempted. [MEDIUM]
8. Engine-level bugs (video/audio desync on pause/unpause, rounding-error drift, audio stalls) are documented in Clone Hero's own changelogs as historically real, with the pause/unpause case now fixed and runtime audio-stall detection/correction added in a recent version — meaning residual desync during actual play can originate from engine runtime behavior, not just an initial offset miscalibration, though current-version fixes reduce this risk. [MEDIUM]
9. A video that plays correctly and appears synced in an external media player can still misbehave inside Clone Hero's own video decoder (precedent: Phase Shift's AVI/Xvid-era pipeline breaking on newer sources), so any computed offset must be validated by testing inside the actual game, not merely confirmed externally. [MEDIUM]
10. Clone Hero's actively-developed successor YARG implements calibration more rigorously, with separate dedicated auto-calibration passes for audio and for video as distinct axes, plus guidance to reduce source-side latency (e.g., TV "Game Mode") since no software offset can compensate for a variable display-internal delay — indicating the broader rhythm-game ecosystem is moving toward exactly the audio-vs-audio-vs-video separation this research recommends, but Clone Hero itself has not adopted it. [MEDIUM]
11. No dedicated third-party tool, Discord bot, or documented community workflow specifically automating Clone Hero background-video offset detection was found; this may reflect a genuine tooling gap or simply that CH charting coordination happens in Discord servers that are not web-indexed. [LOW — absence of evidence, not confirmed absence]

## Cross-Band Themes

### Two decoupled offset problems, one point of confusion
Bands 1 and 3 both independently converge on the same structural point: Clone Hero (and YARG) separate "system/player latency calibration" from "per-song content offset," and users conflating these two axes is a predictable failure mode. Band 1 frames this via CH's own settings menu naming; Band 3 confirms it via YARG's explicit architectural split into separate audio/video auto-calibration passes.
Appeared in: Band 1, Band 3.

### Audio-domain correlation beats every alternative on precision
Band 2 establishes the core technical case (FFT cross-correlation, sub-millisecond precision with sub-sample interpolation, ~2x more precise than visual/motion alignment, and structurally superior to frame-anchored methods capped at a frame-period floor). Band 3 reinforces this from the practitioner-community angle, noting rhythm-game devlogs independently criticize manual tap-tests for conflating latency types — the same argument Band 2 makes computationally.
Appeared in: Band 2, Band 3.

### Manual, human-in-the-loop calibration is the status quo everywhere
Band 1 documents Clone Hero's native calibration as manual and wiki-flagged as unreliable; Band 2 documents that DAWs and other rhythm games (osu!, StepMania, ITG) also default to manual tap-test calibration despite algorithmic alternatives existing; Band 3 confirms no CH/Phase Shift community workflow deviates from manual trial-and-error nudging.
Appeared in: Band 1, Band 2, Band 3.

### Validation must happen inside the actual playback engine
Band 1's changelog evidence (engine-level desync bugs tied to pause/unpause and audio stalls) and Band 3's codec-compatibility pitfall (video synced externally but broken in-engine, per Phase Shift precedent) both point to the same operational conclusion: a computed or nudged offset is not trustworthy until confirmed by playtesting inside Clone Hero itself.
Appeared in: Band 1, Band 3.

## Contradictions and Tensions

None identified as direct contradictions. There is one point of emphasis difference worth flagging rather than a true contradiction: Band 1 frames residual desync risk as largely an engine-bug/runtime issue (now mostly patched), while Band 3 frames residual desync risk as largely a source-video-quality issue (VFR, codec mismatch). Both are plausible and non-exclusive — a fully-corrected offset can still drift from either cause — so the recommended method below addresses both rather than treating them as competing explanations.

## Research Gaps

- No source directly confirms whether Clone Hero's video playback re-syncs to audio position during runtime (e.g., after a stall or frame drop) the way its audio-stall detection/correction does, versus running open-loop from `video_start_time` for the whole song — this matters for whether cross-correlation alone is sufficient or whether engine-level drift compensation is also needed.
- No source specifies the exact expected sign/direction convention or units precision Clone Hero actually accepts/applies for `video_start_time` (confirmed to be milliseconds, but rounding behavior and minimum increment beyond the 1ms/100ms manual nudge steps are unconfirmed).
- No source found a working example of extracting a background video's audio track when the video has no embedded audio at all (silent/muted background footage) — a common case for charting videos — which would break the proposed cross-correlation approach entirely and require a fallback method (e.g., visual/frame-based anchoring despite its lower precision).
- The CH-specific community-tooling gap (Band 3, finding 11) is unresolved: it's unknown whether no such tool exists or whether it exists only in non-indexed Discord servers; a follow-up sweep should search CH-specific Discord archives, GitHub topic tags (`clone-hero`, `chart-tools`), and charting community wikis directly rather than general web search.
- No source tested or benchmarked BBC audio-offset-finder or Jank8/Audio-Desync-Finder specifically against Clone Hero's supported audio formats (Ogg Vorbis, typical for CH stems) — compatibility and accuracy on this specific format combination is assumed, not verified.

## Recommendations

1. **Stop conflating system calibration with per-song video offset.** Leave Settings > Gameplay > Calibration (Audio Offset/Video Offset) alone once set for your hardware — it should not be touched per-song. All background-video sync work happens exclusively through `video_start_time` in that song's `song.ini`.

2. **Pre-flight the source video before computing anything.** Run it through a VFR detector (TimeBolt has one built in) and re-encode to Constant Frame Rate via HandBrake if VFR is detected. Skipping this step means any offset you calculate will drift progressively over the song and no single `video_start_time` value will hold sync end-to-end. Prefer re-encoding to webm/VP8 or MP4(x264) for playback stability, per Clone Hero's documented codec support.

3. **Concrete step-by-step offset-detection method:**
   a. Extract the video's embedded audio track with ffmpeg (`ffmpeg -i video.mp4 -vn -acodec pcm_s16le extracted_audio.wav`).
   b. Identify the chart's reference backing audio (the song stem/mix used for the .chart's actual audio playback — song.ogg or equivalent).
   c. Run BBC's `audio-offset-finder` (`find_offset_between_files()`) or `Jank8/Audio-Desync-Finder` comparing `extracted_audio.wav` against the chart's reference track; note the reported offset in milliseconds and its confidence/standard score.
   d. If BBC's tool reports low confidence (loud/noisy background audio, heavy compression artifacts), fall back to the raw primitive: `scipy.signal.correlate()` + `np.argmax()` on the two waveforms, then refine the peak with parabolic or Gaussian sub-sample interpolation for higher precision.
   e. Convert the resulting lag to milliseconds and enter it as `video_start_time` in song.ini (confirm sign convention empirically: positive should seek further into the video, negative should delay video start, per Band 1's documented semantics — verify with a small test value in-game before trusting the full computed offset).
   f. Load the song in Clone Hero itself (not an external player) and play through, watching for drift specifically at the start, middle, and end of the video — this catches both a wrong static offset and any residual VFR/engine drift the correlation step couldn't see.
   g. If drift appears only late in the video despite step (b)'s CFR re-encode, suspect an engine-level runtime issue (pause/stall handling) rather than a bad offset — update to the latest Clone Hero version, which includes audio-stall detection/correction, before re-diagnosing.

4. **Treat "synced in VLC/ffplay" as necessary but not sufficient.** Codec/container behavior inside Clone Hero's own decoder can differ from a general media player (documented precedent from Phase Shift). Always confirm the final offset in-game.

5. **If no embedded audio exists in the background video** (silent charting footage), audio cross-correlation is not applicable — fall back to the coarser video-frame-anchored approach (an inserted flash-frame or clapperboard-style marker synced against a known audio timestamp, or ffmpeg's `blackdetect`/`freezedetect` against a natural cut point) and accept the resulting frame-period-limited precision (tens of milliseconds) as the practical ceiling for that source.

## Band Reports
- [Band 1: Clone Hero Sync Mechanics](band-1-clone-hero-sync-mechanics.md) -- COMPLETE
- [Band 2: AV Sync & Latency Measurement Techniques](band-2-av-sync-latency-measurement.md) -- COMPLETE
- [Band 3: Community Tools, Workflows & Practical Calibration](band-3-community-tools-practical-calibration.md) -- COMPLETE
