# Wrong-video screen metrics (SPEC C3)

Labelled rows evaluated: 6. Excluded: (blank)=1, unsure=2.

## Confusion matrix (true class x tier 1-2 verdict)

| true | reject | suspect | pass | total |
|---|---|---|---|---|
| right | 1 | 1 | 1 | 3 |
| wrong | 1 | 1 | 1 | 3 |

## Reject metrics

- Hard-reject precision (target >= 95%): 50.0% (1/2)
- Recall of wrong videos by reject: 33.3% (1/3)
- Recall of wrong videos by reject or suspect: 66.7% (2/3)
- False-reject rate on right videos (target <= 2%): 33.3% (1/3)

### Recall by wrong kind

- wrong_gameplay: reject 100.0% (1/1)
- wrong_lyric: reject 0.0% (0/1)
- wrong_other: reject 0.0% (0/1)

### Duration tier on right videos (target false-reject <= 2%)

- hard duration reject: 50.0% (1/2)

## Per-reason breakdown

| reason | on wrong | on right |
|---|---|---|
| duration delta Ns suspect (N) | 3 | 3 |
| reason N (N) | 3 | 3 |

## Tier 3 (fingerprint)

- right -> match: 2
- wrong -> different: 1
- wrong -> uncertain: 1

## False rejects (label right, verdict reject)

- r0 | T0 | C0 | reason 0 (-0); duration delta +3s suspect (-20)

## False accepts (label wrong, verdict pass)

- r2 | wrong_lyric | T2 | C2 | score 60
