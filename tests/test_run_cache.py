"""run_cache: keys, dirs, atomic JSON, DownloadBudget (SPEC-video-sync D5)."""

import json
import os

import pytest

import run_cache as rc


def test_file_key_changes_with_mtime_size_and_path(tmp_path):
    f = tmp_path / "a.bin"
    f.write_bytes(b"abc")
    k1 = rc.file_key(f)
    assert k1 == rc.file_key(str(f))
    assert len(k1) == 40
    os.utime(f, ns=(1, 2_000_000_000))
    k2 = rc.file_key(f)
    assert k2 != k1
    f.write_bytes(b"abcd")
    os.utime(f, ns=(1, 2_000_000_000))
    assert rc.file_key(f) != k2
    g = tmp_path / "b.bin"
    g.write_bytes(b"abcd")
    os.utime(g, ns=(1, 2_000_000_000))
    assert rc.file_key(g) != rc.file_key(f)


def test_pair_key_depends_on_both_inputs_and_algo(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"1")
    b.write_bytes(b"22")
    k = rc.pair_key(a, b, "v1")
    assert k == rc.pair_key(a, b, "v1")
    assert k != rc.pair_key(a, b, "v2")
    assert k != rc.pair_key(b, a, "v1")
    b.write_bytes(b"333")
    assert k != rc.pair_key(a, b, "v1")


def test_cache_dirs_layout(tmp_path):
    d = rc.CacheDirs(tmp_path / ".cache")
    assert d.feat_path("k") == tmp_path / ".cache" / "v2" / "feat" / "k.npz"
    assert d.fp_path("k").name == "k.json" and d.fp_path("k").parent.is_dir()
    assert d.win_path("k").parent == tmp_path / ".cache" / "v2" / "win"
    assert d.budget_path == tmp_path / ".cache" / "download_budget.json"


def test_atomic_write_json_roundtrip_leaves_no_temp(tmp_path):
    p = tmp_path / "sub" / "x.json"
    rc.atomic_write_json(p, {"a": [1, 2], "u": "é"})
    assert rc.read_json(p) == {"a": [1, 2], "u": "é"}
    rc.atomic_write_json(p, {"a": 2})
    assert rc.read_json(p) == {"a": 2}
    assert [f.name for f in p.parent.iterdir()] == ["x.json"]
    assert rc.read_json(tmp_path / "missing.json", "d") == "d"
    (tmp_path / "bad.json").write_text("{trunc")
    assert rc.read_json(tmp_path / "bad.json", "d") == "d"


def test_budget_reserve_commit_persists(tmp_path):
    p = tmp_path / "download_budget.json"
    b = rc.DownloadBudget(p)
    assert b.cap == 50 and b.used == 0 and p.exists()
    t = b.reserve("F1", "http://u", "video")
    assert rc.read_json(p)["used"] == 1  # persisted BEFORE the fetch runs
    b.commit(t, "ok")
    data = rc.read_json(p)
    assert data["used"] == 1 and data["fetches"][0]["result"] == "ok"
    assert data["fetches"][0]["folder"] == "F1" and data["cap"] == 50
    b2 = rc.DownloadBudget(p)
    assert b2.used == 1 and b2.attempted("F1") and not b2.attempted("F2")


def test_budget_refund(tmp_path):
    b = rc.DownloadBudget(tmp_path / "b.json")
    t = b.reserve("F", "u")
    b.refund(t)
    assert b.used == 0 and rc.read_json(b.path)["fetches"] == []
    t = b.reserve("F", "u")
    b.commit(t, "failed")
    with pytest.raises(ValueError):
        b.refund(t)
    assert b.used == 1


def test_crash_after_reserve_cannot_overspend(tmp_path):
    p = tmp_path / "b.json"
    b = rc.DownloadBudget(p, cap=3)
    b.reserve("a", "u")
    b.reserve("b", "u")
    del b  # "crash": no commit, no refund
    b2 = rc.DownloadBudget(p, cap=3)
    assert b2.used == 2 and b2.remaining == 1
    b2.reserve("c", "u")
    with pytest.raises(rc.BudgetExhausted):
        b2.reserve("d", "u")
    assert rc.DownloadBudget(p, cap=3).used == 3


def test_hard_cap_50(tmp_path):
    with pytest.raises(ValueError):
        rc.DownloadBudget(tmp_path / "b.json", cap=51)
    p = tmp_path / "tampered.json"
    p.write_text(json.dumps({"cap": 500, "used": 0, "fetches": []}))
    b = rc.DownloadBudget(p)
    assert b.cap == 50
    for i in range(50):
        b.reserve(f"f{i}", "u")
    with pytest.raises(rc.BudgetExhausted):
        b.reserve("x", "u")
    assert b.used == 50


def test_corrupt_budget_file_refuses_rather_than_resetting(tmp_path):
    p = tmp_path / "b.json"
    p.write_text("{garbage")
    with pytest.raises(rc.BudgetCorrupt):
        rc.DownloadBudget(p)
    assert p.read_text() == "{garbage"
