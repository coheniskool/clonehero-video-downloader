import importlib.util, json
from pathlib import Path

spec = importlib.util.spec_from_file_location("meta_refetch", Path(__file__).resolve().parents[1] / "tools" / "meta_refetch.py")
mr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mr)


class FakeYDL:
    calls = []
    behaviour = {}

    def __init__(self, opts):
        assert opts["skip_download"] is True

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=True):
        assert download is False
        FakeYDL.calls.append(url)
        b = FakeYDL.behaviour.get(url, "ok")
        if b == "private":
            raise Exception("ERROR: [youtube] x: Private video. Sign in")
        if b == "transient":
            raise Exception("HTTP Error 429: Too Many Requests")
        return {"id": url[-3:], "title": "T " + url, "channel": "Ch", "channel_is_verified": True,
                "duration": 200, "view_count": 5, "description": "d" * 900}


def _setup(tmp_path, monkeypatch, urls):
    monkeypatch.setattr(mr.yt_dlp, "YoutubeDL", FakeYDL)
    FakeYDL.calls = []
    scan = tmp_path / "scan.json"
    ents = [{"folder": f"F{i}", "url": u} for i, u in enumerate(urls)] + [{"folder": "nourl", "url": None}]
    scan.write_text(json.dumps(ents), encoding="utf-8")
    return scan, tmp_path / "out.jsonl"


def test_fetch_resume_and_limit(tmp_path, monkeypatch):
    FakeYDL.behaviour = {"u/b": "private"}
    scan, out = _setup(tmp_path, monkeypatch, ["u/a", "u/b", "u/c", "u/d"])
    mr.run(scan, out, limit=2, delay=0, sleep=lambda s: None)
    rows = [json.loads(l) for l in out.read_text().splitlines()]
    assert [r["folder"] for r in rows] == ["F0", "F1"]
    assert rows[0]["title"] == "T u/a" and len(rows[0]["description"]) == 500
    assert rows[1]["availability"] == "unavailable" and rows[1]["transient"] is False
    FakeYDL.calls.clear()
    mr.run(scan, out, delay=0, sleep=lambda s: None)  # resume: only F2, F3 fetched
    assert FakeYDL.calls == ["u/c", "u/d"]
    assert len(out.read_text().splitlines()) == 4


def test_transient_retried_on_next_run_and_duplicate_url_reused(tmp_path, monkeypatch):
    FakeYDL.behaviour = {"u/t": "transient"}
    scan, out = _setup(tmp_path, monkeypatch, ["u/t", "u/x", "u/x"])
    mr.run(scan, out, delay=0, sleep=lambda s: None)
    rows = [json.loads(l) for l in out.read_text().splitlines()]
    assert rows[0]["transient"] is True
    assert FakeYDL.calls.count("u/x") == 1 and rows[2]["folder"] == "F2" and rows[2]["title"]
    FakeYDL.behaviour = {}
    FakeYDL.calls.clear()
    mr.run(scan, out, delay=0, sleep=lambda s: None)
    assert FakeYDL.calls == ["u/t"]
    assert mr.load_done(out)["F0"]["transient"] is False
