# Band 2: AV Sync & Latency Measurement Techniques

**Research question**: I am trying to perfect offset detection for videos in Clone Hero. I need to perfectly synchronize the chart to the video so that played notes sync to the played video. Research the best method to determine the offset.

**Focus questions**:
1. What algorithms exist for automatically detecting the time offset between two related media streams (e.g., cross-correlation of audio waveforms, audio fingerprinting)?
2. How do rhythm games and DAWs typically measure and calibrate input/output/video latency (e.g., osu! universal offset, StepMania sync, DDR/ITG offset wizard)?
3. What tools/libraries exist for automatic audio sync (e.g., ffmpeg, praat, cross-correlation in Python/numpy/scipy, syncstart, audio-offset-finder)?
4. How is video frame delay measured relative to audio (e.g., clapperboard method, flash-frame detection, black-frame detection)?
5. What's the theoretical precision limit of offset detection given audio sample rate vs. video frame rate?

**Status**: COMPLETE

---

## 1. Algorithms for automatically detecting time offset between two related media streams

### Cross-correlation (the core technique)

The dominant method for finding the time offset between two related audio streams is **cross-correlation**: slide one signal against the other across a range of time-shift (lag) values, compute the similarity (sum of products) of the overlapping samples at each shift, and pick the shift that maximizes the correlation value as the estimated offset. A relevant patent describes a "time domain correlation module" that produces a correlation function where each sample at a given timing offset represents the degree of correlation between two audio channels, and a "peak detection module" that reports the offset of the peak as the timing offset between the channels. [GREY-LIT] (https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8531602)

A naive time-domain cross-correlation is O(n²) in signal length; practical implementations instead compute it via **FFT** (cross-correlation theorem: correlate in time domain = multiply one signal's FFT by the complex conjugate of the other's FFT, then inverse-FFT), which is O(n log n). The tool `Audio-Desync-Finder` uses FFT-based cross-correlation and additionally applies **parabolic interpolation around the correlation peak** to resolve the delay to sub-sample precision — down to a fraction of a millisecond — rather than being limited to one-sample-period resolution. [GREY-LIT] (https://github.com/Jank8/Audio-Desync-Finder)

### MFCC-based cross-correlation (robust to codec/loudness differences)

BBC's `audio-offset-finder` improves on raw-waveform cross-correlation by first converting both signals to **Mel-Frequency Cepstral Coefficients (MFCCs)**, standardizing them, and cross-correlating the MFCC sequences instead of raw samples. This makes matching "relatively robust to noise (encoding, compression, etc.)," i.e. it still works when the two audio streams went through different lossy encodes or loudness normalization. Reported accuracy is "typically to within about 0.01s" (10 ms). The library also reports a "standard score" reflecting how prominent/confident the correlation peak is, useful for auto-rejecting bad matches. [GREY-LIT] (https://github.com/bbc/audio-offset-finder, README: https://github.com/bbc/audio-offset-finder/blob/master/README.md)

### Audio fingerprinting

For matching a short clip against a large reference (e.g., Shazam-style identification), **audio fingerprinting** builds compact hashes from spectrogram peaks and matches hashes rather than correlating raw or cepstral audio directly. This is more robust to heavy noise/distortion but is typically used to identify *which* track matches, not to achieve fine-grained sync precision for two known-identical sources. No primary source was fetched benchmarking fingerprinting-based offset precision in this pass [UNVERIFIED].

### Minimal implementation pattern

A short DEV Community write-up demonstrates the minimal-code version: load both files (e.g. via `librosa`/`scipy`), compute cross-correlation via `scipy.signal.correlate()` (FFT method), take `np.argmax()` of the correlation array to find the index of highest similarity, then divide that sample index by the sample rate to get the offset in seconds. This is presented as effective both for locating a short clip inside a longer recording and for synchronizing two related audio files. [WEB-SOURCE] (https://dev.to/hiisi13/find-an-audio-within-another-audio-in-10-lines-of-python-1866)

### Relevant multi-camera sync tooling (audio vs. visual detection compared)

A multi-camera video-synchronization tool documented at mintlify.wiki uses two parallel detection strategies that are directly analogous to the Clone Hero problem: **audio-based sync** via acoustic transients (claps, door slams, distinct sounds), and **visual/motion-based sync** via distinct non-repetitive movement (e.g. a clapperboard clap or hand gesture) across camera feeds. The tool designates one stream as reference and computes the temporal shift of others relative to it, reporting a confidence score (0.0-1.0, ≥0.8 considered "excellent"). Critically, its own accuracy figures show **audio-based alignment is roughly twice as precise as visual/motion-based alignment**: audio sync error is typically under 0.05s (50ms) while visual/motion sync targets under 0.1s (100ms), with manual frame-level verification via a seek bar aiming for ±1 frame. This directly supports the conclusion that, for Clone Hero, **audio-to-audio cross-correlation is the higher-precision offset-detection path** compared to any video-frame-based heuristic. [GREY-LIT] (https://mintlify.wiki/shahnawazsyed/video_synchronization/guides/interpreting-results)

---

## 2. How rhythm games and DAWs measure and calibrate input/output/video latency

### osu! universal offset

osu!'s "Universal Offset" (a.k.a. global offset) shifts the timing of a beatmap's audio relative to its visual hit objects and hit-sounds, applied identically across all beatmaps, to compensate for a player's personal auditory/visual perception delay or system audio latency. Positive values move gameplay elements earlier relative to the audio. The game ships an "Offset Wizard" for calibrating this value, and community guidance also describes a manual alternative: select a low-BPM beatmap, max out the difficulty/overall-difficulty setting for tight hit windows, play it, and observe via replay whether hit-sounds land on the beat, then iteratively adjust. Because adjustments are on the order of single milliseconds, players are advised the effect is not something you can reliably "see," only feel/hear during play. Notably, osu!'s universal offset **cannot correct for input-to-hitsound latency** (i.e., time from physical key press to the game registering/sounding it) — it only synchronizes audio timing with visual hit objects, meaning the tool targets audio/visual sync specifically, not full round-trip input latency. [GREY-LIT/WEB-SOURCE] (https://osu.ppy.sh/wiki/en/Offset/Universal_offset — wiki content per search snippet; https://osu.ppy.sh/community/forums/topics/308370)

### StepMania / ITG offset calibration and the "9ms bias"

StepMania includes a built-in "Calibrate Audio Sync" screen that determines the machine's global offset using a **null-synced metronome file**: presumably the player taps in time with metronome clicks and the software computes the systematic lead/lag of the player's taps relative to the audio, then stores that as `GlobalOffsetSeconds` in `Preferences.ini`. The guidance notes calibration is easier if input polling rate is set to 1ms, since "it's hard to get your offset perfect if the input is only checked every 12ms" — i.e., **input-polling granularity is itself a source of sync error, independent of any audio/video algorithm**. [GREY-LIT] (https://www.stepmania.com/forums/general-questions/show/1673, https://meow.garden/eliminating-the-9ms-bias/)

Historically, arcade dance games have their own acoustic latency: sound takes roughly 3ms to travel from cabinet speakers to the player. In The Groove (ITG), built on StepMania, shipped with a **-12ms offset** baked in. When players began adding custom/homebrew songs to these machines, they empirically found they needed to add roughly **+9ms** to a song's individual offset for it to feel "on sync" relative to the ITG-calibrated machine baseline — this **9ms bias became a de facto community standard** embedded in many ITG-styled song packs (independent of the underlying hardware reason, which is now largely obsolete). Some modern step-artists ship both a 9ms-biased and a 0ms/"null offset" version of the same pack to accommodate different setups. [GREY-LIT] (https://meow.garden/eliminating-the-9ms-bias/)

Broader community data (aggregated across StepMania-based games) suggests **tap-to-metronome calibration tests typically converge on offset values in the 10-50ms range** for a typical computer setup, varying by hardware (audio driver buffer size, display latency, controller/pad polling rate). General calibration guidance recommends **adjusting in small increments (5-10ms)** and re-testing the same section 2-3 times per change to confirm perceived sync before committing to a value. [WEB-SOURCE] (search-aggregated result, not independently corroborated by a single fetched primary source — treat as [UNVERIFIED] for the specific numeric range)

### Rhythm Quest devlog — a from-scratch tap-test calibration design (useful engineering reference)

The indie rhythm game *Rhythm Quest*'s devlog #10 describes building a latency-calibration tap test from scratch, and its design notes are directly useful for offset-detection UX. Key points:
- The author explicitly notes **"we can never measure a single type of latency by itself using a tap test"** — a tap test conflates audio latency, visual latency, and input latency into one combined number, and cannot cleanly separate them.
- Rather than a large sample with statistical trimming (their note: "usually you'd take 10 or so and throw out the min and max"), their implementation deliberately uses **only 4 tap samples**, relying on the player's own visual perception of consistency across the 4 taps (shown on screen) to self-correct, rather than pure statistical averaging.
- Because isolating visual and input latency independently is hard without hurting gameplay feel, the practical design choice was to calibrate primarily for **audio offset**, and let players adapt to residual small visual/input latencies through normal play.
- No hard numeric precision is claimed; success is defined qualitatively as making tap inconsistency "immediately obvious by sight" so players can self-correct quickly.
This reinforces a generalizable lesson: **manual/tap-based calibration is inherently a blended measurement of multiple latency sources**, whereas signal-level cross-correlation (Section 1) isolates the *audio-to-audio* offset specifically and cleanly, without input-device or perceptual noise — an argument in favor of an automated cross-correlation approach for Clone Hero over a "tap to calibrate" UX, if the underlying video and chart audio are directly comparable signals. [GREY-LIT] (https://rhythmquestgame.com/devlog/10.html)

### DAW / professional audio-video sync practice

The professional post-production equivalent of a rhythm-game offset wizard is the **clapperboard/slate method** — see Section 4 for full detail, since it is fundamentally a video-frame-delay measurement technique rather than an input-latency calibration technique.

---

## 3. Tools/libraries for automatic audio sync

### bbc/audio-offset-finder
Python library/CLI (`pip install audio-offset-finder`). Functions: `find_offset_between_files()` and `find_offset_between_buffers()` (the latter useful if you already have decoded audio in memory, e.g. extracted from a video via ffmpeg). Uses FFmpeg internally for transcoding, so it supports any audio/video format FFmpeg can decode — meaning it could be pointed directly at a Clone Hero backing-track file and a chart-video's extracted audio track. Tested on Python 3.8-3.12, Linux/Windows/macOS. Method: standardized-MFCC cross-correlation (Section 1), reporting offset in seconds plus a confidence/"standard score." Typical reported accuracy: ~0.01s (10ms). [GREY-LIT] (https://github.com/bbc/audio-offset-finder, https://pypi.org/project/audio-offset-finder/)

### Jank8/Audio-Desync-Finder
Python script with a GUI for detecting desync between a video's own audio track and a separate audio file. Uses FFT-based cross-correlation plus **parabolic peak interpolation**, claiming sub-millisecond delay resolution — the most precision-focused tool found in this pass. Directly relevant to Clone Hero's use case (video vs. separate audio/chart) since it's designed exactly for video-vs-audio desync rather than audio-vs-audio. [GREY-LIT] (https://github.com/Jank8/Audio-Desync-Finder)

### MaPePeR/audio-offset-finder
A separately maintained project sharing the BBC tool's name/concept, found alongside it in search results; not independently differentiated in this pass — likely a fork or independent reimplementation of the same cross-correlation approach. [GREY-LIT] (https://github.com/MaPePeR/audio-offset-finder — not fetched in full)

### otrenav/audio-cross-correlation
A more generic Python audio cross-correlation analysis tool supporting WAV and HDF5 file formats — lower-level than the offset-finder tools above (a toolkit rather than a turnkey CLI). [GREY-LIT] (https://github.com/otrenav/audio-cross-correlation — not fetched in full)

### Raw scipy/numpy approach (DIY / most controllable)
The minimal pattern — load both audio streams, `scipy.signal.correlate()` (FFT-backed), `np.argmax()` to find the peak, divide by sample rate — is the base primitive that all of the above tools build on. Building this directly gives full control to add parabolic/Gaussian sub-sample interpolation (Section 5) and to tune for Clone Hero's specific audio (e.g., isolating a percussive/transient-rich stem for a cleaner correlation peak). [WEB-SOURCE] (https://dev.to/hiisi13/find-an-audio-within-another-audio-in-10-lines-of-python-1866)

### ffmpeg-based approaches
ffmpeg itself does not perform automatic cross-correlation sync detection, but is the standard tool for (a) extracting/demuxing audio tracks from video for external correlation analysis, (b) applying a known offset once determined (via the `-itsoffset` flag to shift either stream's start time, or `-async 1` to auto-stretch audio start when it's ahead of video), and (c) black/freeze-frame detection filters (`blackdetect`, `blackframe`, `freezedetect`) that could be repurposed to detect a flash-frame or blank-frame sync marker if one were embedded in a chart video. [GREY-LIT] (https://wjwoodrow.wordpress.com/2013/02/04/correcting-for-audiovideo-sync-issues-with-the-ffmpeg-programs-itsoffset-switch/, https://hhsprings.bitbucket.io/docs/programming/examples/ffmpeg/video_data_visualization/drawtext_drawgraph_blackframe_freezedetect.html, https://github.com/FFmpeg/FFmpeg/blob/master/libavfilter/vf_freezedetect.c)

*(Praat — a phonetics-focused speech analysis tool — appeared as a suggested search term but no source specifically documenting Praat-based cross-correlation offset detection was found or fetched in this pass; Praat's scripting language does support cross-correlation via its `Sound: Cross-correlate` function per general product knowledge, but this specific claim is [UNVERIFIED] against a fetched primary source in this research pass.)*

---

## 4. Measuring video frame delay relative to audio

### The clapperboard/slate method (film/TV industry standard)

The clapperboard is the long-standing industry-standard device for audio-video sync in film and TV production. It works by creating **two simultaneous, unambiguous reference events**: a sharp visual event (the exact video frame at which the clapper sticks make contact) and a sharp audio event (the "clap" transient recorded on the audio track). In post-production, an editor (or automated tool) aligns the **video frame showing stick contact** with the **audio waveform's peak/transient** for that clap, which pins the two streams together with frame-level accuracy. This remains standard practice even in modern automated pipelines as a reliable redundancy, and is codified in industry protocol (e.g., referenced under SAG-AFTRA Basic Agreement Section 42 and IATSE Local 600 guidelines requiring slate identification on scripted productions). Modern "smart slates" additionally embed LTC (Linear Timecode) audio for fully automated frame-accurate ingestion without manual visual alignment. [GREY-LIT] (https://www.studiobinder.com/blog/how-to-use-a-film-slate/, https://en.wikipedia.org/wiki/Clapperboard, general search-aggregated summary)

### Flash-frame / transient-marker detection as a generalization

The clapperboard principle generalizes to any **synchronized audio+visual impulse marker**: a bright flash frame in the video paired with a sharp audio click/beep at the same instant. A hobbyist "electronic clapperboard" project explicitly automates this — it produces a synchronized beep + flash, and uses ffmpeg to detect the beep (audio transient) and the flash (a very bright/white frame, detectable as a video luminance spike — the inverse of ffmpeg's `blackdetect`, which looks for very *dark* sustained frames) to automatically compute and apply the audio/video offset. This is the closest documented analog to "artificially embedding a sync marker" rather than relying on the natural audio content already present in both streams. [GREY-LIT] (https://hackaday.io/project/5941-electronic-clapper-board-automatic-sync)

### Black-frame / freeze-frame detection (ffmpeg)

ffmpeg ships filters directly usable for frame-delay-adjacent measurement:
- **`blackdetect`**: scans a video and reports groups of consecutive frames whose luminance stays below a threshold (`pix_th`) for at least a minimum duration (`d`), i.e. sustained black segments (useful for detecting a "black frame" sync marker or leader/intro that both source and target should align on). Example invocation: `ffmpeg -i VIDEO.mp4 -vf "blackdetect=d=0.05:pix_th=0.10" -an -f null - 2>&1 | grep blackdetect`. [GREY-LIT] (https://blog.gdeltproject.org/using-ffmpegs-blackdetect-filter-to-identify-commercial-blocks/)
- **`blackframe`**: like `blackdetect` but reports *every individual* black frame (not ranges), giving frame-number-level granularity rather than duration ranges. [GREY-LIT] (https://hhsprings.bitbucket.io/docs/programming/examples/ffmpeg/video_data_visualization/drawtext_drawgraph_blackframe_freezedetect.html)
- **`freezedetect`**: detects frozen (near-static, low-motion) segments of video, which combined with `silencedetect` on the audio track can find where video and audio simultaneously "start" or "stop," a coarse but fully automatable way to locate a shared start marker (e.g., a countdown or intro) without needing a physical clapperboard. [GREY-LIT] (https://github.com/FFmpeg/FFmpeg/blob/master/libavfilter/vf_freezedetect.c)

### Applicability caveat for Clone Hero

None of these video-domain techniques (clapperboard, flash-frame, black-frame) are directly usable for Clone Hero *unless* the chart video contains an artificially embedded sync marker (flash+beep) or a naturally occurring one (e.g., a countdown, a distinct scene cut at a known chart timestamp). If the video is an unmodified music video/gameplay-cam with no embedded marker, the **audio-to-audio cross-correlation approach (Section 1) remains the only automatic, marker-free technique**, since it only requires that the video's own audio track and the chart's reference audio track share the same underlying recording (even if re-encoded, trimmed, or slightly re-mixed).

---

## 5. Theoretical precision limit of offset detection given audio sample rate vs. video frame rate

### Audio-domain precision: far below one sample period, in practice

Raw cross-correlation is inherently limited to whole-sample resolution — at a 48kHz sample rate, the "sample period" is ~20.8 microseconds (1/48000 s), and at 44.1kHz it's ~22.7 microseconds. But whole-sample resolution is not the real-world floor: cross-correlation results can be refined via **sub-sample interpolation of the correlation peak**. The two most common interpolation methods are:
- **Parabolic (quadratic) interpolation**: fit a parabola through the correlation peak and its two neighboring samples, and solve for the true (non-integer) peak location. This is popular for its simplicity/computational cheapness, but "produces a high estimation bias" whose magnitude depends on where the true delay falls relative to the sampling grid, and the bias worsens at low sample-rate-to-signal-bandwidth ratios. [PEER-REVIEWED domain, summarized via search] (https://www.sciencedirect.com/science/article/abs/pii/S0161734685710073, https://ieeexplore.ieee.org/document/9446462)
- **Gaussian interpolation**: models the correlation peak as a Gaussian rather than a parabola, and is reported as "a better and more robust approximation," yielding higher sub-sample precision than the parabolic fit, particularly for band-limited/oscillatory signals like audio. [PEER-REVIEWED domain, summarized via search] (search-aggregated, primary sources at https://ieeexplore.ieee.org/document/753016/ and related ScienceDirect articles — not independently fetched in full in this pass)

In practice, tools like `Audio-Desync-Finder` claim **"a fraction of a millisecond"** using FFT cross-correlation + parabolic interpolation [GREY-LIT] (https://github.com/Jank8/Audio-Desync-Finder), while BBC's MFCC-based `audio-offset-finder` — which trades some precision for robustness to codec differences — reports **~10ms** typical accuracy [GREY-LIT] (https://github.com/bbc/audio-offset-finder). This spread (sub-millisecond vs. 10ms) illustrates that the achievable precision is not fixed by sample rate alone; it depends heavily on the correlation domain used (raw waveform vs. MFCC), the interpolation method, and signal quality/similarity between the two streams.

### Video-domain precision: bounded by frame period, not by any interpolation

Video frame rate imposes a much coarser hard floor. At 24fps the frame period is ~41.7ms; at 30fps it's ~33.3ms; at 60fps it's ~16.7ms. Unlike audio, there is generally no meaningful "sub-frame interpolation" for a discrete video sequence in typical playback — a video frame either displays at a given moment or it doesn't, so **any technique that establishes sync via a specific video frame (clapperboard, flash-frame, black-frame detection) is fundamentally limited to ±0.5 frame period of precision** (i.e., ±20.8ms at 24fps, ±16.7ms at 30fps, ±8.3ms at 60fps), before any additional error from detection algorithm imprecision. This is corroborated indirectly by the multi-camera sync tool's own reported accuracy split: audio-based alignment achieves <0.05s (50ms) error while visual/motion-based alignment only reaches <0.1s (100ms), consistent with video's coarser native resolution constraining any video-anchored method. [GREY-LIT] (https://mintlify.wiki/shahnawazsyed/video_synchronization/guides/interpreting-results)

### Practical implication for Clone Hero

Since Clone Hero ultimately needs to align a **chart's note-timing (audio-referenced, effectively continuous/high-resolution)** to a **video's audio track**, the theoretical and practical precision ceiling is set by the **audio cross-correlation approach**, not by the video's frame rate — audio-to-audio correlation can resolve offsets far finer than a single video frame period (sub-millisecond with good interpolation, vs. tens of milliseconds for a single frame at typical video frame rates). This means: (1) the offset-detection step itself should operate purely in the audio domain (extract audio from the video via ffmpeg, cross-correlate against the chart's reference audio track, refine with parabolic/Gaussian sub-sample interpolation), and (2) the resulting precision will be well within a single video frame's duration, so the video's frame rate becomes the limiting factor only for how smoothly the *visual playback* can be shifted to match — not for how precisely the underlying numeric offset can be determined. Frame-rate-driven audio buffering standards reinforce that audio and video timing already interlock at the frame level in professional formats: e.g., NTSC video at 29.97 Hz synchronizes with audio in a repeating pattern of 1602/1601/1602/1601/1602 samples per frame over a 5-frame cycle at 48kHz, and content mastered at 24fps/48kHz uses exactly 2000 audio samples per video frame, both illustrating that audio sample-level granularity is already the finer-grained reference clock that video frame boundaries are quantized against in professional AV engineering. [GREY-LIT] (frame/sample-count figures per search-aggregated patent summaries; treat exact NTSC 1602/1601 pattern and 2000-samples-per-frame figures as [UNVERIFIED] pending a fetched primary source, though they are consistent with well-established NTSC drop-frame audio engineering conventions)

---

## Sources

- https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8531602 [GREY-LIT]
- https://github.com/bbc/audio-offset-finder [GREY-LIT]
- https://github.com/bbc/audio-offset-finder/blob/master/README.md [GREY-LIT]
- https://pypi.org/project/audio-offset-finder/ [GREY-LIT]
- https://github.com/Jank8/Audio-Desync-Finder [GREY-LIT]
- https://github.com/MaPePeR/audio-offset-finder [GREY-LIT]
- https://github.com/otrenav/audio-cross-correlation [GREY-LIT]
- https://dev.to/hiisi13/find-an-audio-within-another-audio-in-10-lines-of-python-1866 [WEB-SOURCE]
- https://mintlify.wiki/shahnawazsyed/video_synchronization/guides/interpreting-results [GREY-LIT]
- https://osu.ppy.sh/wiki/en/Offset/Universal_offset [GREY-LIT] (fetch blocked HTTP 403; summarized from search snippet only)
- https://osu.ppy.sh/community/forums/topics/308370 [WEB-SOURCE]
- https://www.stepmania.com/forums/general-questions/show/1673 [GREY-LIT]
- https://meow.garden/eliminating-the-9ms-bias/ [WEB-SOURCE]
- https://rhythmquestgame.com/devlog/10.html [GREY-LIT]
- https://wiki.clubfantastic.dance/Sync [GREY-LIT] (fetch returned no article body; not usable as a citation source)
- https://wjwoodrow.wordpress.com/2013/02/04/correcting-for-audiovideo-sync-issues-with-the-ffmpeg-programs-itsoffset-switch/ [WEB-SOURCE]
- https://hhsprings.bitbucket.io/docs/programming/examples/ffmpeg/video_data_visualization/drawtext_drawgraph_blackframe_freezedetect.html [GREY-LIT]
- https://github.com/FFmpeg/FFmpeg/blob/master/libavfilter/vf_freezedetect.c [GREY-LIT] (primary source, official FFmpeg repo)
- https://blog.gdeltproject.org/using-ffmpegs-blackdetect-filter-to-identify-commercial-blocks/ [WEB-SOURCE]
- https://www.studiobinder.com/blog/how-to-use-a-film-slate/ [WEB-SOURCE]
- https://en.wikipedia.org/wiki/Clapperboard [GREY-LIT]
- https://hackaday.io/project/5941-electronic-clapper-board-automatic-sync [GREY-LIT]
- https://www.sciencedirect.com/science/article/abs/pii/S0161734685710073 [PEER-REVIEWED] (abstract-level, per search snippet)
- https://ieeexplore.ieee.org/document/9446462 [PEER-REVIEWED] (abstract-level, per search snippet)
- https://ieeexplore.ieee.org/document/753016/ [PEER-REVIEWED] (abstract-level, per search snippet)
- https://www.researchgate.net/publication/222432059_On_the_application_of_cross_correlation_function_to_subsample_discrete_time_delay_estimation [PEER-REVIEWED] (abstract-level, per search snippet)

Status: COMPLETE
