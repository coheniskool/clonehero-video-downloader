import csv, importlib.util, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


msl = _load("make_screen_labels")
es = _load("eval_screen")


def _fixture(tmp_path, n=6):
    scan, refetch = [], []
    for i in range(n):
        f = f"F:\\Songs\\Artist{i} - Song{i}"
        scan.append({"folder": f, "ini": {"name": f"Song{i}", "artist": f"Artist{i}", "song_length": "200000"}})
        refetch.append({"folder": f, "url": f"https://y/{i}", "title": f"Artist{i} - Song{i} (Official Video)",
                        "channel": f"Artist{i}VEVO", "duration": 205, "description": "x", "error": None})
    sp, rp = tmp_path / "scan.json", tmp_path / "refetch.jsonl"
    sp.write_text(json.dumps(scan), encoding="utf-8")
    rp.write_text("\n".join(json.dumps(r) for r in refetch), encoding="utf-8")
    return sp, rp


def test_make_labels_blind_and_resumable(tmp_path):
    sp, rp = _fixture(tmp_path)
    calls = []

    def fake_search(q):
        calls.append(q)
        return [{"title": f"{q} lyrics", "channel": "Lyr", "duration": 200, "url": "https://y/s" + str(len(calls)),
                 "description": ""}]
    songs = msl.load_songs(sp)
    cache = tmp_path / "search.jsonl"
    msl.harvest(songs, cache, 3, 2, 1, 0, search=fake_search, sleep=lambda s: None)
    assert len(calls) == 6
    msl.harvest(songs, cache, 3, 2, 1, 0, search=fake_search, sleep=lambda s: None)
    assert len(calls) == 6  # resumed, nothing re-run
    rows, source = msl.build_rows(songs, rp, cache, 8, 1)
    assert len(rows) == 8 and all(r["label"] == "" for r in rows)
    assert not any("search" in json.dumps(r) and "source" in r for r in rows)
    assert any(v.startswith("search:") for v in source.values()) and "stored" in source.values()


def test_eval_metrics(tmp_path):
    base = {"folder": "F:\\Songs\\A - S", "name": "S", "artist": "A", "song_length": "200000"}
    rows = [
        {**base, "row_id": "r1", "title": "A - S (Official Video)", "channel": "AVEVO", "duration": "203",
         "description": "", "label": "right"},
        {**base, "row_id": "r2", "title": "A - S (Lyrics)", "channel": "Lyr", "duration": "203",
         "description": "", "label": "wrong_lyric"},
        {**base, "row_id": "r3", "title": "A - S Clone Hero Expert FC", "channel": "G", "duration": "203",
         "description": "", "label": "wrong_gameplay"},
        {**base, "row_id": "r4", "title": "A - S (Official Video)", "channel": "Zed", "duration": "203",
         "description": "", "label": "wrong_other"},   # false accept candidate
        {**base, "row_id": "r5", "title": "A - S Lyrics", "channel": "Z", "duration": "203",
         "description": "", "label": "right"},         # false reject
        {**base, "row_id": "r6", "title": "x", "channel": "y", "duration": "1", "description": "", "label": "unsure"},
    ]
    p = tmp_path / "labels.csv"
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    out = tmp_path / "metrics.md"
    md = es.main(["--labels", str(p), "--out", str(out)])
    assert out.exists()
    assert "Labelled rows evaluated: 5" in md and "unsure=1" in md
    assert "| right | 1 | 0 | 1 | 2 |" in md or "| right | 1 |" in md
    assert "r5" in md.split("## False rejects")[1].split("## False accepts")[0]
    assert "r4" in md.split("## False accepts")[1]
    assert "Skipped" in md  # no audio paths -> tier 3 skipped


def test_eval_empty(tmp_path):
    p = tmp_path / "l.csv"
    p.write_text("row_id,title,label\nr1,t,\n", encoding="utf-8")
    md = es.main(["--labels", str(p), "--out", str(tmp_path / "m.md")])
    assert "nothing to evaluate" in md


def test_eval_split_even_odd(tmp_path):
    base = {"folder": r"F:\Songs\A - S", "name": "S", "artist": "A", "song_length": "200000", "description": "",
            "channel": "AVEVO", "duration": "203", "title": "A - S (Official Video)", "label": "right"}
    rows = [{**base, "row_id": f"r{i:04d}"} for i in (1, 2, 3)]
    p = tmp_path / "labels.csv"
    with open(p, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    out = tmp_path / "m.md"
    assert "Labelled rows evaluated: 1." in es.main(["--labels", str(p), "--out", str(out), "--split", "even"])
    assert "Labelled rows evaluated: 2." in es.main(["--labels", str(p), "--out", str(out), "--split", "odd"])
    md = es.main(["--labels", str(p), "--out", str(out)])
    assert "Labelled rows evaluated: 3." in md and "## Split summary" in md and "| odd |" in md
