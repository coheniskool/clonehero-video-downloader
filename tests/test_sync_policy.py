"""Table-driven tests for the A9 never-overwrite rule (sync_policy.decide_write)."""

import pytest

import sync_policy as module


def decide(**kw):
	args = dict(existing_ms=1000, existing_origin="unrecorded", existing_conf=None,
				new_ms=1000, conf=0.9, spread_ms=3.0, agree=True, flags=(),
				status="ok", fingerprint=None)
	args.update(kw)
	return module.decide_write(**args)


# (id, kwargs, write, status, value)
CASES = [
	# row 1: status != ok or conf < accept -> never
	("status_review", dict(status="review", conf=0.99), False, "review", None),
	("status_edit_flag", dict(status="edit_suspected", conf=0.99), False, "edit_suspected", None),
	("conf_below_accept", dict(existing_ms=None, conf=0.69), False, "low_confidence", None),
	("conf_at_accept_unset_agree", dict(existing_ms=None, conf=0.70, agree=True), True, "written", 1000),
	# row 2: E unset
	("unset_agree_ok", dict(existing_ms=None, conf=0.75, agree=True), True, "written", 1000),
	("unset_no_agree_low", dict(existing_ms=None, conf=0.80, agree=False), False, "review", None),
	("unset_no_agree_boundary_085", dict(existing_ms=None, conf=0.85, agree=False), True, "written", 1000),
	("unset_no_agree_just_below_085", dict(existing_ms=None, conf=0.849, agree=False), False, "review", None),
	("zero_treated_as_unset", dict(existing_ms=0, conf=0.75, agree=True, new_ms=-120.4), True, "written", -120),
	# row 3: |N-E| <= 20
	("agrees_exact", dict(existing_ms=1000, new_ms=1000), False, "agrees_existing", None),
	("agrees_at_20", dict(existing_ms=1000, new_ms=1020), False, "agrees_existing", None),
	("agrees_at_minus_20", dict(existing_ms=1000, new_ms=980), False, "agrees_existing", None),
	# row 4: 20 < |N-E| <= 500
	("small_21ms_ok", dict(existing_ms=1000, new_ms=1021), True, "written", 1021),
	("small_500_ok", dict(existing_ms=1000, new_ms=1500), True, "written", 1500),
	("small_no_agree", dict(new_ms=1100, agree=False), False, "review", None),
	("small_spread_10_ok", dict(new_ms=1100, spread_ms=10.0), True, "written", 1100),
	("small_spread_over_10", dict(new_ms=1100, spread_ms=10.1), False, "review", None),
	("small_conf_below_accept", dict(new_ms=1100, conf=0.69), False, "low_confidence", None),
	("small_conf_070_ok", dict(new_ms=1100, conf=0.70), True, "written", 1100),
	# row 5: |N-E| > 500
	("big_501_ok", dict(existing_ms=1000, new_ms=1501, conf=0.85), True, "written", 1501),
	("big_conf_below_085", dict(new_ms=2000, conf=0.849), False, "review", None),
	("big_no_agree", dict(new_ms=2000, agree=False), False, "review", None),
	("big_fingerprint_different", dict(new_ms=2000, fingerprint="different"), False, "review", None),
	("big_fingerprint_uncertain_ok", dict(new_ms=2000, fingerprint="uncertain"), True, "written", 2000),
	("big_fingerprint_match_ok", dict(new_ms=2000, fingerprint="match"), True, "written", 2000),
	("big_fingerprint_missing_ok", dict(new_ms=2000, fingerprint=None), True, "written", 2000),
	("big_with_flags", dict(new_ms=2000, flags=("vfr",)), False, "review", None),
	("big_negative_delta", dict(existing_ms=1000, new_ms=-500, conf=0.9), True, "written", -500),
	# row 6: v2 origin needs conf >= conf_old + 0.05
	("v2_small_conf_enough", dict(existing_origin="v2", existing_conf=0.80, new_ms=1100, conf=0.85),
	 True, "written", 1100),
	("v2_small_conf_not_enough", dict(existing_origin="v2", existing_conf=0.80, new_ms=1100, conf=0.84),
	 False, "review", None),
	("v2_big_conf_not_enough", dict(existing_origin="v2", existing_conf=0.88, new_ms=3000, conf=0.90),
	 False, "review", None),
	("v2_big_conf_enough", dict(existing_origin="v2", existing_conf=0.80, new_ms=3000, conf=0.90),
	 True, "written", 3000),
	("v2_agrees_no_margin_needed", dict(existing_origin="v2", existing_conf=0.95, new_ms=1010, conf=0.75),
	 False, "agrees_existing", None),
	("v2_low_conf_old_boundary", dict(existing_origin="v2", existing_conf=0.70, new_ms=1100, conf=0.75),
	 True, "written", 1100),
	# human round value gets no credit: treated like unrecorded, so a 300 ms change is just a small change
	("human_round_value_no_credit", dict(existing_ms=1000, existing_origin="unrecorded", new_ms=1300, conf=0.72),
	 True, "written", 1300),
]


@pytest.mark.parametrize("case_id,kw,write,status,value", CASES, ids=[c[0] for c in CASES])
def test_a9_table(case_id, kw, write, status, value):
	result = decide(**kw)
	assert result.write is write
	assert result.status == status
	assert result.value == value


def test_written_value_is_rounded_integer():
	result = decide(existing_ms=None, new_ms=1234.5678)
	assert result.value == 1235 and isinstance(result.value, int)


def test_zero_existing_is_reported():
	assert decide(existing_ms=0, new_ms=500, conf=0.9).existing_zero is True
	assert decide(existing_ms=None).existing_zero is False


def test_idempotent_after_write():
	first = decide(existing_ms=None, new_ms=1234.4)
	second = decide(existing_ms=first.value, existing_origin="v2", existing_conf=0.9, new_ms=1234.4)
	assert first.write and not second.write and second.status == "agrees_existing"


def test_silent_video_nan_free_low_conf_never_writes():
	# a silent video yields conf 0 and a non-ok status; nothing may be written
	result = decide(existing_ms=None, conf=0.0, status="no_audio")
	assert not result.write and result.status == "no_audio"
