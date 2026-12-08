"""Wrong-video screen evaluation (SPEC-video-sync C3, task T14).

Reads the labelled CSV (research/eval/screen_labels.csv; columns of screen_candidates.csv with `label` filled:
right|wrong_lyric|wrong_gameplay|wrong_cover_live|wrong_other; `unsure` or blank rows are excluded and counted),
runs video_screen tiers 1-2 (screen_metadata incl. screen_duration) and, only when the row has optional
`song_audio` and `video_audio` paths that exist, tier 3 (fingerprint; otherwise skipped).
Writes research/eval/screen_metrics.md. Read-only on inputs.
Usage: python tools/eval_screen.py [--labels PATH] [--out PATH] [--split even|odd|all]
--split keeps rows whose numeric row_id is even (tuning set) or odd (held-out set); with `all` (default)
a split summary table (even / odd / all headline metrics) is added to the report.
"""
import argparse, csv, re, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import video_screen  # noqa: E402

WRONG = {"wrong_lyric", "wrong_gameplay", "wrong_cover_live", "wrong_other"}
VALID = WRONG | {"right"}
PRED = ["reject", "suspect", "pass"]


def _num(x):
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def reason_key(r):
    return re.sub(r"[-+]?\d+(?:\.\d+)?", "N", r).strip()


def classify(row, fp_cache=None):
    cand = {"title": row.get("title"), "channel": row.get("channel"),
            "duration": _num(row.get("duration")), "description": row.get("description")}
    song = {"name": row.get("name"), "artist": row.get("artist"), "album": row.get("album"),
            "folder": Path(row.get("folder") or "").name, "song_length": _num(row.get("song_length"))}
    res = video_screen.screen_metadata(cand, song)
    fp = None
    sa, va = row.get("song_audio"), row.get("video_audio")
    if sa and va and Path(sa).exists() and Path(va).exists():
        try:
            fp = video_screen.compare_audio_fingerprint(sa, va, cache=fp_cache)
        except Exception as ex:
            fp = {"verdict": f"error: {ex}"[:80]}
    return res, fp


def evaluate(rows):
    used, excluded = [], Counter()
    for r in rows:
        lab = (r.get("label") or "").strip()
        if lab in VALID:
            used.append(r)
        else:
            excluded[lab or "(blank)"] += 1
    results = []
    for r in used:
        res, fp = classify(r)
        results.append((r, res, fp))
    return results, excluded


def pct(a, b):
    return "n/a" if not b else f"{100.0 * a / b:.1f}% ({a}/{b})"


def render(results, excluded):
    L = ["# Wrong-video screen metrics (SPEC C3)", ""]
    n = len(results)
    L.append(f"Labelled rows evaluated: {n}. Excluded: "
             + (", ".join(f"{k}={v}" for k, v in sorted(excluded.items())) or "none") + ".")
    if not n:
        return "\n".join(L + ["", "No labelled rows; nothing to evaluate."]) + "\n"
    cm = defaultdict(Counter)
    for r, res, _ in results:
        cls = "right" if r["label"].strip() == "right" else "wrong"
        cm[cls][res.verdict] += 1
    L += ["", "## Confusion matrix (true class x tier 1-2 verdict)", "",
          "| true | reject | suspect | pass | total |", "|---|---|---|---|---|"]
    for cls in ("right", "wrong"):
        L.append(f"| {cls} | " + " | ".join(str(cm[cls][p]) for p in PRED) + f" | {sum(cm[cls].values())} |")
    tp, fp_n = cm["wrong"]["reject"], cm["right"]["reject"]
    n_wrong, n_right = sum(cm["wrong"].values()), sum(cm["right"].values())
    L += ["", "## Reject metrics", "",
          f"- Hard-reject precision (target >= 95%): {pct(tp, tp + fp_n)}",
          f"- Recall of wrong videos by reject: {pct(tp, n_wrong)}",
          f"- Recall of wrong videos by reject or suspect: "
          f"{pct(tp + cm['wrong']['suspect'], n_wrong)}",
          f"- False-reject rate on right videos (target <= 2%): {pct(fp_n, n_right)}",
          "", "### Recall by wrong kind", ""]
    for kind in sorted(WRONG):
        sub = [x for x in results if x[0]["label"].strip() == kind]
        if sub:
            L.append(f"- {kind}: reject {pct(sum(1 for _, s, _ in sub if s.verdict == 'reject'), len(sub))}")
    dur = [(r, res) for r, res, _ in results if r["label"].strip() == "right" and res.duration_check]
    L += ["", "### Duration tier on right videos (target false-reject <= 2%)", "",
          f"- hard duration reject: {pct(sum(1 for _, s in dur if s.duration_check == 'hard'), len(dur))}"]
    reasons = defaultdict(lambda: [0, 0])  # key -> [on wrong, on right]
    for r, res, _ in results:
        i = 1 if r["label"].strip() == "right" else 0
        for k in {reason_key(x) for x in res.reasons}:
            reasons[k][i] += 1
    L += ["", "## Per-reason breakdown", "", "| reason | on wrong | on right |", "|---|---|---|"]
    for k, (w, rt) in sorted(reasons.items(), key=lambda kv: (-sum(kv[1]), kv[0])):  # ties by name: stable report
        L.append(f"| {k} | {w} | {rt} |")
    fps = [(r, fp) for r, _, fp in results if fp]
    L += ["", "## Tier 3 (fingerprint)", ""]
    if fps:
        c = Counter((("right" if r["label"].strip() == "right" else "wrong"), fp.get("verdict")) for r, fp in fps)
        L += [f"- {k[0]} -> {k[1]}: {v}" for k, v in sorted(c.items())]
    else:
        L.append("Skipped: no rows with existing song_audio/video_audio paths.")
    L += ["", "## False rejects (label right, verdict reject)", ""]
    bad = [(r, s) for r, s, _ in results if r["label"].strip() == "right" and s.verdict == "reject"]
    L += [f"- {r.get('row_id')} | {r['title']} | {r['channel']} | {'; '.join(s.reasons)}" for r, s in bad] or ["none"]
    L += ["", "## False accepts (label wrong, verdict pass)", ""]
    bad = [(r, s) for r, s, _ in results if r["label"].strip() != "right" and s.verdict == "pass"]
    L += [f"- {r.get('row_id')} | {r['label']} | {r['title']} | {r['channel']} | score {s.score}"
          for r, s in bad] or ["none"]
    return "\n".join(L) + "\n"


def row_split(row):
    m = re.search(r"\d+", row.get("row_id") or "")
    return None if not m else ("even" if int(m.group(0)) % 2 == 0 else "odd")


def headline(results):
    cm = defaultdict(Counter)
    for r, res, _ in results:
        cm["right" if r["label"].strip() == "right" else "wrong"][res.verdict] += 1
    tp, fp_n = cm["wrong"]["reject"], cm["right"]["reject"]
    n_wrong, n_right = sum(cm["wrong"].values()), sum(cm["right"].values())
    cl = [x for x in results if x[0]["label"].strip() == "wrong_cover_live"]
    return [pct(tp, tp + fp_n), pct(fp_n, n_right), pct(tp, n_wrong),
            pct(tp + cm["wrong"]["suspect"], n_wrong), pct(cm["wrong"]["pass"], n_wrong),
            pct(sum(1 for _, s, _ in cl if s.verdict == "reject"), len(cl))]


def split_summary(rows):
    L = ["", "## Split summary (even row_id = tuning set, odd = held-out)", "",
         "| split | reject precision (>=95%) | false-reject on right (<=2%) | wrong recall by reject "
         "| wrong recall by reject+suspect | wrong passed | cover_live reject recall |",
         "|---|---|---|---|---|---|---|"]
    for name in ("even", "odd", "all"):
        res, _ = evaluate([r for r in rows if name == "all" or row_split(r) == name])
        L.append(f"| {name} | " + " | ".join(headline(res)) + " |")
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--labels", default=str(ROOT / "research" / "eval" / "screen_labels.csv"))
    ap.add_argument("--out", default=str(ROOT / "research" / "eval" / "screen_metrics.md"))
    ap.add_argument("--split", choices=["even", "odd", "all"], default="all",
                    help="evaluate only even (tuning) or odd (held-out) numeric row_ids")
    a = ap.parse_args(argv)
    with open(a.labels, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if a.split != "all":
        rows = [r for r in rows if row_split(r) == a.split]
    results, excluded = evaluate(rows)
    md = render(results, excluded)
    marker = "\n\n## Confusion matrix"
    insert = [f"Split: {a.split} (numeric row_id parity)."] if a.split != "all" else split_summary(rows)
    md = md.replace(marker, "\n" + "\n".join(insert) + marker, 1)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(md, encoding="utf-8")
    print(f"evaluated {len(results)} rows -> {a.out}")
    return md


if __name__ == "__main__":
    main()
