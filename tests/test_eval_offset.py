import csv, importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("eval_offset", Path(__file__).resolve().parents[1] / "tools" / "eval_offset.py")
eo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eo)


def _res(off, conf=0.9, status="ok", flags=()):
    return dict(offset=off, conf=conf, status=status, flags=list(flags), spread=1.0, time_s=0.1)


def test_build_row_errors_and_agreement():
    job = dict(meta=dict(id="x", kind="clean", truth_offset="100", existing_ini="90", expect_match="1"))
    row = eo.build_row(job, dict(A=_res(101.5), B=_res(110.0), v1=_res(None, None, "error")))
    assert row["A_err"] == 1.5 and row["agree_AB"] == 1
    assert row["A_minus_existing"] == 11.5 and row["v1_err"] == ""


def test_summarize_and_percentiles():
    assert eo._pct([1, 2, 3, 4, 5], .5) == 3
    synth = []
    for i, (kind, t, st) in enumerate([("clean", 100, "ok"), ("clean", -50, "ok"), ("negative", "", "ok")]):
        job = dict(meta=dict(id=str(i), kind=kind, truth_offset=str(t), existing_ini="",
                             expect_match="0" if kind == "negative" else "1", expect_flag="", degrade=""))
        synth.append(eo.build_row(job, dict(A=_res(float(t or 5) + 2, status=st), B=_res(float(t or 5)), v1=_res(None, None, "error"))))
    real = [eo.build_row(dict(meta=dict(id="r", existing_ini="10")), dict(A=_res(12), B=_res(13), v1=_res(11)))]
    text = eo.summarize(synth, real)
    assert "wrongly accepted by A (status ok): 1/1" in text
    assert "A vs B" in text and "negative" in text


def test_csv_roundtrip(tmp_path):
    eo.write_csv(tmp_path / "o.csv", ["id", "A_offset"], [dict(id="a", A_offset=1, extra=2)])
    assert list(csv.DictReader(open(tmp_path / "o.csv")))[0]["id"] == "a"
