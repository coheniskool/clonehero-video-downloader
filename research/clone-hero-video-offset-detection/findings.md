---
research_id: clone-hero-video-offset-detection
question: I am trying to perfect offset detection for videos in Clone Hero. I need to perfectly synchronize the chart to the video so that played notes sync to the played video. Research the best method to determine the offset.
date: 2026-07-11
bands_completed: 3/3
total_sources: ~22
status: complete
evidence_quality: "6/11 key findings HIGH, 4/11 MEDIUM, 1/11 LOW (explicitly flagged absence-of-evidence)"
---

# Findings: Perfect Offset Detection for Videos in Clone Hero

## Recovery Context
- **Phase reached**: Phase 5 complete (synthesis, claim sweep, direction decision)
- **Direction decisions**: CONCLUDE (see below)
- **Open questions**: see Research Gaps in synthesis.md

## Key Findings

1. Clone Hero has five distinct, non-interchangeable offset/timing mechanisms; only `video_start_time` (song.ini) controls background-video-to-audio alignment. [HIGH]
2. The in-game Settings > Gameplay > Calibration "Audio/Video Offset" is system-latency calibration for hit-window judging — NOT a per-song video sync tool. Conflating the two is a likely source of user error. [HIGH]
3. No official or community algorithmic method exists for computing `video_start_time`; standard practice is manual nudge-and-playtest via the pause-menu control. [HIGH]
4. Audio-domain cross-correlation (FFT-based, optionally sub-sample interpolated) is the dominant, well-validated technique for computing offset between two audio signals, with mature open-source tools (BBC `audio-offset-finder`, `Jank8/Audio-Desync-Finder`) directly applicable. [HIGH]
5. Audio-based alignment is measurably more precise (sub-ms to ~10ms) than any video-frame-anchored technique (frame-period floor of tens of ms), and frame methods require an embedded sync marker unmarked gameplay video won't have. [HIGH]
6. Manual tap-test/ear-eye calibration conflates audio, visual, and input latency into one inseparable number — an argument favoring algorithmic audio correlation when a clean audio-vs-audio comparison is possible. [MEDIUM]
7. Variable Frame Rate (VFR) source video causes progressive, cumulative desync that a static `video_start_time` cannot correct — must re-encode to Constant Frame Rate (CFR) first. [MEDIUM]
8. Engine-level bugs (pause/unpause desync, rounding-error drift, audio stalls) are documented in CH's own changelogs; current-version fixes reduce but may not eliminate this risk. [MEDIUM]
9. A video synced in an external player can still misbehave inside Clone Hero's own decoder (Phase Shift precedent) — validate in-engine, not just externally. [MEDIUM]
10. YARG (CH's successor) implements separate dedicated auto-calibration passes for audio and video — the ecosystem is moving toward the audio/video separation this research recommends, but CH itself hasn't adopted it. [MEDIUM]
11. No dedicated third-party tool/Discord bot automating CH background-video offset detection was found — absence of evidence, not confirmed absence (CH charting coordination is largely non-indexed Discord). [LOW]

## Evidence Map

| # | Claim | Grade | Source | Band |
|---|-------|-------|--------|------|
| 1 | `video_start_time` is the sole video-sync mechanism | GROUNDED | wiki.clonehero.net/.../songini-guide | 1 |
| 2 | Calibration menu ≠ per-song video offset | GROUNDED | wiki.clonehero.net/.../calibrating-audio-and-video | 1 |
| 3 | No algorithmic offset method; manual nudge is standard | GROUNDED | wiki.clonehero.net/.../custom-content; Phase Shift Steam forum | 1, 3 |
| 4 | FFT cross-correlation is the dominant offset-detection algorithm | GROUNDED | github.com/bbc/audio-offset-finder; github.com/Jank8/Audio-Desync-Finder | 2 |
| 5 | Audio correlation more precise than frame-anchored methods | GROUNDED | mintlify.wiki multi-camera sync benchmark | 2 |
| 6 | Tap tests conflate latency types | GROUNDED | ddrkirbyisq.medium.com Rhythm Quest devlog 10 | 2, 3 |
| 7 | VFR causes cumulative drift; needs CFR re-encode | GROUNDED | timebolt.io VFR explainer | 3 |
| 8 | Engine-level desync bugs (pause/unpause, rounding) | GROUNDED | github.com/clonehero-game/releases changelog | 1 |
| 9 | External-player sync ≠ in-engine sync | GROUNDED (analogy from predecessor engine) | steamcommunity.com Phase Shift forum | 3 |
| 10 | YARG has separate audio/video auto-calibration | GROUNDED | wiki.yarg.in/wiki/Help:Calibration | 3 |
| 11 | No CH-specific auto-detection tool found | INFERRED (absence of evidence) | search coverage gap, self-flagged | 3 |

## Gaps and Next Steps

- Unconfirmed whether CH video playback re-syncs to audio at runtime (post-stall/frame-drop) or runs open-loop from `video_start_time`.
- `video_start_time` sign convention/rounding behavior beyond the documented 1ms/100ms manual nudge steps is unconfirmed — verify empirically with a small test value before trusting a computed offset.
- No tested fallback for background videos with no embedded audio track (silent footage) — cross-correlation would not apply; frame-marker methods would be the fallback at lower (frame-period) precision.
- BBC audio-offset-finder / Jank8 Audio-Desync-Finder were not benchmarked specifically against Clone Hero's typical Ogg Vorbis stems — assumed compatible via ffmpeg, not verified.
- CH-specific community tooling gap unresolved — a follow-up would need to search CH's Discord archives and GitHub topic tags directly rather than general web search.

## Direction Decision

DIRECTION: CONCLUDE
RATIONALE: All three bands completed with strong source coverage (6 HIGH + 4 MEDIUM of 11 key findings); the research question ("best method to determine the offset") has a clear, well-evidenced answer — audio-domain cross-correlation mapped onto `video_start_time` — with actionable caveats (VFR/CFR, in-engine validation) that were independently corroborated across bands. Remaining gaps (runtime re-sync behavior, exact rounding semantics, silent-video fallback) are refinements, not blockers to a working method.
CONFIDENCE: 0.8
NEXT BANDS: none
PIVOT COUNT: 0 of 2 maximum
