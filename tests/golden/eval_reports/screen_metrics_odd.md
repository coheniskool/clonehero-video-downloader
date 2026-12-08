# Wrong-video screen metrics (SPEC C3)

Labelled rows evaluated: 75. Excluded: none.
Split: odd (numeric row_id parity).

## Confusion matrix (true class x tier 1-2 verdict)

| true | reject | suspect | pass | total |
|---|---|---|---|---|
| right | 0 | 4 | 25 | 29 |
| wrong | 40 | 0 | 6 | 46 |

## Reject metrics

- Hard-reject precision (target >= 95%): 100.0% (40/40)
- Recall of wrong videos by reject: 87.0% (40/46)
- Recall of wrong videos by reject or suspect: 87.0% (40/46)
- False-reject rate on right videos (target <= 2%): 0.0% (0/29)

### Recall by wrong kind

- wrong_cover_live: reject 50.0% (4/8)
- wrong_gameplay: reject 92.9% (13/14)
- wrong_lyric: reject 100.0% (7/7)
- wrong_other: reject 94.1% (16/17)

### Duration tier on right videos (target false-reject <= 2%)

- hard duration reject: 0.0% (0/29)

## Per-reason breakdown

| reason | on wrong | on right |
|---|---|---|
| channel matches artist (N) | 4 | 10 |
| duration delta Ns out of range | 14 | 0 |
| official video (N) | 0 | 12 |
| hard keyword: fc | 9 | 0 |
| duration delta Ns suspect (N) | 6 | 2 |
| hard keyword: lyrics | 7 | 0 |
| hard keyword: karaoke | 5 | 0 |
| difficulty term: Expert | 4 | 0 |
| hard keyword: reaction | 4 | 0 |
| hard keyword: N% | 3 | 0 |
| hard keyword: lyric | 3 | 0 |
| hard keyword: lyric video | 3 | 0 |
| hard keyword: rock band | 3 | 0 |
| performance keyword: live | 3 | 0 |
| Topic channel (N) | 1 | 1 |
| description mentions: rock band N | 2 | 0 |
| hard keyword: clone hero | 2 | 0 |
| hard keyword: gameplay | 2 | 0 |
| VEVO channel (N) | 0 | 1 |
| description mentions rock band (N) | 1 | 0 |
| hard keyword: drum cover | 1 | 0 |
| hard keyword: pro drums | 1 | 0 |
| hard keyword: rbN | 1 | 0 |
| hard keyword: rbn | 1 | 0 |
| hard keyword: reacts | 1 | 0 |
| official audio (N) | 0 | 1 |
| performance keyword: @ venue | 1 | 0 |
| performance keyword: cover | 1 | 0 |

## Tier 3 (fingerprint)

Skipped: no rows with existing song_audio/video_audio paths.

## False rejects (label right, verdict reject)

none

## False accepts (label wrong, verdict pass)

- r0025 | wrong_cover_live | Don't Tell Me What To Dream- God Forbid | cardnut29 | score 70
- r0043 | wrong_cover_live | Andy Timmons plays Headed For The Ditch | Andy Timmons Guitar X-perience | score 70
- r0085 | wrong_gameplay | Bluefusion - Industrialized | YMRED | score 70
- r0111 | wrong_cover_live | Black Tide – 'Show Me the Way' | SPIN | score 70
- r0117 | wrong_other | Attack Attack! -  Stick Stickly TAB | 拾貓Pickcat | score 70
- r0131 | wrong_cover_live | Edenshade - "Another Purity Failing" In-Studio | Edenshade | score 90
