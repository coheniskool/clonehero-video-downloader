# Chroma cross-check of method A

Method: STFT chroma (hop 23.2 ms), 5 windows x 30 s, NCC with parabolic refinement, reference = sum of all
stems. Not tuned to agree with A. A-accepted pairs available in cache: 49.

### All sampled rows
- rows 49, chroma produced an offset on 49
- |A-chroma| <= 30 ms: 49/49 rows (49/49 of those with a chroma value)
- |A-chroma| <= 60 ms: 49/49 rows (49/49 of those with a chroma value)
- |A-chroma| <= 100 ms: 49/49 rows (49/49 of those with a chroma value)
- median |A-chroma| 1.0 ms, p90 3.0 ms

### Group A_ok (random A-accepted)
- rows 34, chroma produced an offset on 34
- |A-chroma| <= 30 ms: 34/34 rows (34/34 of those with a chroma value)
- |A-chroma| <= 60 ms: 34/34 rows (34/34 of those with a chroma value)
- |A-chroma| <= 100 ms: 34/34 rows (34/34 of those with a chroma value)
- median |A-chroma| 1.5 ms, p90 3.6 ms

### Group A_ok_differs_from_ini (A vs ini > 50 ms)
- rows 15, chroma produced an offset on 15
- |A-chroma| <= 30 ms: 15/15 rows (15/15 of those with a chroma value)
- |A-chroma| <= 60 ms: 15/15 rows (15/15 of those with a chroma value)
- |A-chroma| <= 100 ms: 15/15 rows (15/15 of those with a chroma value)
- median |A-chroma| 0.9 ms, p90 2.5 ms

## Disagreements > 100 ms or no chroma result (0)

| id | group | A | chroma | ini | chroma windows (ms) | ncc |
|---|---|---|---|---|---|---|

## Likely reasons (manual inspection)

None needed: there were no disagreements above 100 ms and no missing chroma results. Only 49 A-accepted pairs exist in the cache, so the sample is 34 random plus 15 where A differs from the ini by more than 50 ms (fewer than the 40 requested random rows).
