# Plan: video sync v2 (spec: ../SPEC-video-sync.md — read it; the task table in its section E is authoritative)

Tasks T1–T20 and dependencies are defined in `SPEC-video-sync.md` § "Task table". One commit per task; `.venv/Scripts/python -m pytest` stays green; never weaken a test.

## Execution rules added 2026-12-05 (Aaron: "this work should be in the overnight queue")
- All **long jobs run through nightq** (`~/Projects/nightq`, `nightq.cmd add ...`, window 23:17–06:45, one job at a time, on AC): T6 corpus build, T7 eval, T12 meta refetch, T18 dry run, T19 apply run. Chain with `--after`. Each job's argv is a resumable, cached command (`run_cache.py`), so an interrupted job reruns cheaply.
- Short dev-time checks (unit tests, a 5-song smoke) run directly.
- T19 (library write) is enqueued only after T8 and T15 (Opus tuning) are committed and T18's dry-run diff has been reviewed by the manager.
- Download budget: 50 YouTube media fetches total, persisted in `.cache/download_budget.json`.
