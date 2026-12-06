# Research Plan: Perfect Offset Detection for Videos in Clone Hero

**Question**: I am trying to perfect offset detection for videos in Clone Hero. I need to perfectly synchronize the chart to the video so that played notes sync to the played video. Research the best method to determine the offset.

**Bands**: 3 (default)

## Task Ledger

| Task ID | Description | Assigned To | Status | Notes |
|---------|-------------|-------------|--------|-------|
| T1 | Clone Hero Sync Mechanics: Answer 5 focus questions | Band 1 agent | pending | |
| T2 | AV Sync & Latency Measurement Techniques: Answer 5 focus questions | Band 2 agent | pending | |
| T3 | Community Tools, Workflows & Practical Calibration: Answer 5 focus questions | Band 3 agent | pending | |
| T-synth | Synthesize all band findings | Synthesis agent | blocked | Blocked by T1-T3 |
| T-sweep | Claim sweep verification | Main agent | blocked | Blocked by T-synth |
| T-direction | Direction decision | Main agent | blocked | Blocked by T-sweep |

## Verification Log

| # | Claim | Source | Evidence Grade | Status | Band |
|---|-------|--------|---------------|--------|------|
| (populated during Phase 5 claim sweep) | | | | | |

## Band Details

### Band 1 — Clone Hero Sync Mechanics
Focus:
1. How does Clone Hero define and apply offset settings (global audio offset, chart-specific "Offset" in song.ini, video `video_start_time`)?
2. What is the exact relationship between chart note timing, audio offset, and video_start_time in Clone Hero's .chart/.ini format?
3. What calibration tools does Clone Hero provide natively (e.g. built-in calibration screen, audio calibration in settings) and how accurate are they?
4. How do charters currently sync background videos to charts (common workflow in Moonscraper/EOF/Sekai)?
5. What known bugs or quirks exist around video offset/sync in Clone Hero (frame rate mismatches, video codec seek issues, hardware decode delay)?

Search terms: "Clone Hero video_start_time", "Clone Hero song.ini offset", "Clone Hero audio calibration", "Moonscraper video sync", "Clone Hero chart video background sync tutorial"

### Band 2 — AV Sync & Latency Measurement Techniques
Focus:
1. What algorithms exist for automatically detecting the time offset between two related media streams (e.g., cross-correlation of audio waveforms, audio fingerprinting)?
2. How do rhythm games and DAWs typically measure and calibrate input/output/video latency (e.g., osu! universal offset, StepMania sync, DDR/ITG offset wizard)?
3. What tools/libraries exist for automatic audio sync (e.g., ffmpeg, praat, cross-correlation in Python/numpy/scipy, syncstart, audio-offset-finder)?
4. How is video frame delay measured relative to audio (e.g., clapperboard method, flash-frame detection, black-frame detection)?
5. What's the theoretical precision limit of offset detection given audio sample rate vs. video frame rate?

Search terms: "audio offset detection algorithm cross correlation", "automatic audio video sync tool", "rhythm game offset calibration algorithm", "audio-offset-finder github", "clapperboard sync detection ffmpeg"

### Band 3 — Community Tools, Workflows & Practical Calibration
Focus:
1. What community-built tools or scripts exist specifically for Clone Hero/GH charting to auto-detect or verify offset (e.g., charting Discord tools, Python scripts, YARG)?
2. What manual calibration procedures do experienced charters recommend (test patterns, click tracks, metronome sync tests)?
3. How does YARG (Clone Hero's spiritual successor) handle offset/calibration, and are there lessons transferable?
4. What are common pitfalls (variable frame rate video, container timestamp drift, audio device buffer latency) that break "perfect" sync even after offset is set?
5. Are there existing forum/Reddit/Discord discussions with concrete recommended offset-detection workflows for CH videos?

Search terms: "Clone Hero charting Discord offset tool", "YARG calibration offset", "clone hero background video sync guide", "chart video offset python script", "rhythm game charting audio video calibration reddit"

## Output Directory
`research/clone-hero-video-offset-detection/`
