# Wrong-video screen metrics (SPEC C3)

Labelled rows evaluated: 150. Excluded: none.

## Confusion matrix (true class x tier 1-2 verdict)

| true | reject | suspect | pass | total |
|---|---|---|---|---|
| right | 5 | 25 | 27 | 57 |
| wrong | 75 | 16 | 2 | 93 |

## Reject metrics

- Hard-reject precision (target >= 95%): 93.8% (75/80)
- Recall of wrong videos by reject: 80.6% (75/93)
- Recall of wrong videos by reject or suspect: 97.8% (91/93)
- False-reject rate on right videos (target <= 2%): 8.8% (5/57)

### Recall by wrong kind

- wrong_cover_live: reject 12.5% (2/16)
- wrong_gameplay: reject 93.9% (31/33)
- wrong_lyric: reject 100.0% (8/8)
- wrong_other: reject 94.4% (34/36)

### Duration tier on right videos (target false-reject <= 2%)

- hard duration reject: 3.5% (2/57)

## Per-reason breakdown

| reason | on wrong | on right |
|---|---|---|
| duration delta Ns out of range | 31 | 2 |
| channel matches artist (N) | 9 | 17 |
| official video (N) | 1 | 21 |
| hard keyword: fc | 19 | 1 |
| duration delta Ns suspect (N) | 10 | 4 |
| hard keyword: reaction | 10 | 0 |
| description mentions: rock band | 7 | 2 |
| hard keyword: lyrics | 8 | 0 |
| hard keyword: rock band | 8 | 0 |
| hard keyword: karaoke | 7 | 0 |
| difficulty term: Expert | 6 | 0 |
| hard keyword: N% | 5 | 0 |
| live (N) | 5 | 0 |
| official audio (N) | 0 | 4 |
| hard keyword: lyric video | 4 | 0 |
| hard keyword: lyric | 4 | 0 |
| Topic channel (N) | 1 | 2 |
| hard keyword: gameplay | 3 | 0 |
| cover (N) | 3 | 0 |
| hard keyword: clone hero | 3 | 0 |
| hard keyword: reacts | 2 | 0 |
| difficulty term: Hard | 2 | 0 |
| Nk (N) | 0 | 1 |
| VEVO channel (N) | 0 | 1 |
| description mentions: karaoke | 1 | 0 |
| difficulty term: HARD | 1 | 0 |
| hard keyword: instrumental | 1 | 0 |
| hard keyword: drum cover | 1 | 0 |
| visualizer (N) | 1 | 0 |

## Tier 3 (fingerprint)

Skipped: no rows with existing song_audio/video_audio paths.

## False rejects (label right, verdict reject)

- r0044 | A LIFE DIVIDED - Doesn't Count (2011) // Official Music Video // AFM Records | AFM Records | official video (+20); duration delta -25s out of range
- r0086 | Billy Joel - I Go To Extremes (Official Video) | Billy Joel | channel matches artist (+20); official video (+20); duration delta -43s out of range
- r0099 | Grammatrain - "The Last Sound" music video | Seattle Sounders FC | hard keyword: fc
- r0104 | Children of Nova - The Fall of Aphonia Music Video | Mega64 | description mentions: rock band
- r0148 | Cate Sparks - Angels We Have Heard On High | Atomic K Records & Productions | description mentions: rock band

## False accepts (label wrong, verdict pass)

- r0025 | wrong_cover_live | Don't Tell Me What To Dream- God Forbid | cardnut29 | score 70
- r0131 | wrong_cover_live | Edenshade - "Another Purity Failing" In-Studio | Edenshade | score 75
