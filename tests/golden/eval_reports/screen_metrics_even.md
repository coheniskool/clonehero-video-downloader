# Wrong-video screen metrics (SPEC C3)

Labelled rows evaluated: 75. Excluded: none.
Split: even (numeric row_id parity).

## Confusion matrix (true class x tier 1-2 verdict)

| true | reject | suspect | pass | total |
|---|---|---|---|---|
| right | 0 | 5 | 23 | 28 |
| wrong | 41 | 6 | 0 | 47 |

## Reject metrics

- Hard-reject precision (target >= 95%): 100.0% (41/41)
- Recall of wrong videos by reject: 87.2% (41/47)
- Recall of wrong videos by reject or suspect: 100.0% (47/47)
- False-reject rate on right videos (target <= 2%): 0.0% (0/28)

### Recall by wrong kind

- wrong_cover_live: reject 50.0% (4/8)
- wrong_gameplay: reject 94.7% (18/19)
- wrong_lyric: reject 100.0% (1/1)
- wrong_other: reject 94.7% (18/19)

### Duration tier on right videos (target false-reject <= 2%)

- hard duration reject: 0.0% (0/28)

## Per-reason breakdown

| reason | on wrong | on right |
|---|---|---|
| duration delta Ns out of range | 14 | 0 |
| channel matches artist (N) | 5 | 7 |
| duration delta Ns suspect (N) | 7 | 4 |
| hard keyword: fc | 10 | 0 |
| official video (N) | 1 | 9 |
| hard keyword: reaction | 6 | 0 |
| hard keyword: rock band | 5 | 0 |
| official audio (N) | 0 | 3 |
| description mentions: rock band N | 2 | 0 |
| difficulty term: Expert | 2 | 0 |
| difficulty term: Hard | 2 | 0 |
| hard keyword: N% | 2 | 0 |
| hard keyword: karaoke | 2 | 0 |
| performance keyword: cover | 2 | 0 |
| performance keyword: live | 2 | 0 |
| Nk (N) | 0 | 1 |
| Topic channel (N) | 0 | 1 |
| description mentions rock band (N) | 1 | 0 |
| description mentions: karaoke | 1 | 0 |
| hard keyword: clone hero | 1 | 0 |
| hard keyword: fbfc | 1 | 0 |
| hard keyword: gameplay | 1 | 0 |
| hard keyword: instrumental | 1 | 0 |
| hard keyword: lyric | 1 | 0 |
| hard keyword: lyric video | 1 | 0 |
| hard keyword: lyrics | 1 | 0 |
| hard keyword: pro drums | 1 | 0 |
| hard keyword: pro keys | 1 | 0 |
| hard keyword: rbN | 1 | 0 |
| hard keyword: rbn | 1 | 0 |
| hard keyword: reacts | 1 | 0 |
| performance keyword: @ venue | 1 | 0 |
| visualizer (N) | 1 | 0 |

## Tier 3 (fingerprint)

Skipped: no rows with existing song_audio/video_audio paths.

## False rejects (label right, verdict reject)

none

## False accepts (label wrong, verdict pass)

none
