# Wrong-video screen metrics (SPEC C3)

Labelled rows evaluated: 150. Excluded: none.

## Split summary (even row_id = tuning set, odd = held-out)

| split | reject precision (>=95%) | false-reject on right (<=2%) | wrong recall by reject | wrong recall by reject+suspect | wrong passed | cover_live reject recall |
|---|---|---|---|---|---|---|
| even | 100.0% (41/41) | 0.0% (0/28) | 87.2% (41/47) | 100.0% (47/47) | 0.0% (0/47) | 50.0% (4/8) |
| odd | 97.6% (40/41) | 3.4% (1/29) | 87.0% (40/46) | 87.0% (40/46) | 13.0% (6/46) | 50.0% (4/8) |
| all | 98.8% (81/82) | 1.8% (1/57) | 87.1% (81/93) | 93.5% (87/93) | 6.5% (6/93) | 50.0% (8/16) |

## Confusion matrix (true class x tier 1-2 verdict)

| true | reject | suspect | pass | total |
|---|---|---|---|---|
| right | 1 | 9 | 47 | 57 |
| wrong | 81 | 6 | 6 | 93 |

## Reject metrics

- Hard-reject precision (target >= 95%): 98.8% (81/82)
- Recall of wrong videos by reject: 87.1% (81/93)
- Recall of wrong videos by reject or suspect: 93.5% (87/93)
- False-reject rate on right videos (target <= 2%): 1.8% (1/57)

### Recall by wrong kind

- wrong_cover_live: reject 50.0% (8/16)
- wrong_gameplay: reject 93.9% (31/33)
- wrong_lyric: reject 100.0% (8/8)
- wrong_other: reject 94.4% (34/36)

### Duration tier on right videos (target false-reject <= 2%)

- hard duration reject: 0.0% (0/57)

## Per-reason breakdown

| reason | on wrong | on right |
|---|---|---|
| duration delta Ns out of range | 28 | 0 |
| channel matches artist (N) | 9 | 17 |
| official video (N) | 1 | 21 |
| hard keyword: fc | 19 | 1 |
| duration delta Ns suspect (N) | 13 | 6 |
| hard keyword: reaction | 10 | 0 |
| hard keyword: lyrics | 8 | 0 |
| hard keyword: rock band | 8 | 0 |
| hard keyword: karaoke | 7 | 0 |
| difficulty term: Expert | 6 | 0 |
| hard keyword: N% | 5 | 0 |
| performance keyword: live | 5 | 0 |
| official audio (N) | 0 | 4 |
| description mentions: rock band N | 4 | 0 |
| hard keyword: lyric | 4 | 0 |
| hard keyword: lyric video | 4 | 0 |
| Topic channel (N) | 1 | 2 |
| hard keyword: gameplay | 3 | 0 |
| performance keyword: cover | 3 | 0 |
| hard keyword: clone hero | 3 | 0 |
| hard keyword: reacts | 2 | 0 |
| hard keyword: rbn | 2 | 0 |
| description mentions rock band (N) | 2 | 0 |
| hard keyword: pro drums | 2 | 0 |
| difficulty term: Hard | 2 | 0 |
| performance keyword: @ venue | 2 | 0 |
| hard keyword: rbN | 2 | 0 |
| Nk (N) | 0 | 1 |
| hard keyword: pro keys | 1 | 0 |
| VEVO channel (N) | 0 | 1 |
| description mentions: karaoke | 1 | 0 |
| hard keyword: instrumental | 1 | 0 |
| hard keyword: drum cover | 1 | 0 |
| hard keyword: fbfc | 1 | 0 |
| visualizer (N) | 1 | 0 |

## Tier 3 (fingerprint)

Skipped: no rows with existing song_audio/video_audio paths.

## False rejects (label right, verdict reject)

- r0099 | Grammatrain - "The Last Sound" music video | Seattle Sounders FC | hard keyword: fc

## False accepts (label wrong, verdict pass)

- r0025 | wrong_cover_live | Don't Tell Me What To Dream- God Forbid | cardnut29 | score 70
- r0043 | wrong_cover_live | Andy Timmons plays Headed For The Ditch | Andy Timmons Guitar X-perience | score 70
- r0085 | wrong_gameplay | Bluefusion - Industrialized | YMRED | score 70
- r0111 | wrong_cover_live | Black Tide – 'Show Me the Way' | SPIN | score 70
- r0117 | wrong_other | Attack Attack! -  Stick Stickly TAB | 拾貓Pickcat | score 70
- r0131 | wrong_cover_live | Edenshade - "Another Purity Failing" In-Studio | Edenshade | score 90
