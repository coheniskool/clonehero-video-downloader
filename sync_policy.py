"""Never-overwrite rule for song.ini offsets (SPEC-video-sync.md A9).

Pure decision logic, no I/O. ``decide_write`` answers: given the existing
song.ini offset ``E`` and a newly measured offset ``N``, may ``N`` be written?
"""

from dataclasses import dataclass

ACCEPT_CONF = 0.70          # A6 accept band
STRONG_CONF = 0.85          # E unset without cross-check, or |N-E| > 500 ms
AGREE_MS = 20.0             # |N-E| <= this -> keep E
SMALL_DELTA_MS = 500.0      # small-change band upper bound
SMALL_DELTA_MAX_SPREAD_MS = 10.0
V2_CONF_MARGIN = 0.05       # replacing a v2 value needs conf_old + this
_EPS = 1e-9

ORIGIN_V2 = "v2"
ORIGIN_UNRECORDED = "unrecorded"   # human values and v1 writes: no credit


@dataclass(frozen=True)
class WriteDecision:
    write: bool
    value: int | None      # integer round(N) when write is True
    status: str            # written | agrees_existing | review | low_confidence | <flag status>
    reason: str
    existing_zero: bool = False   # E == 0 was treated as unset (reported)


def decide_write(*, existing_ms, existing_origin=ORIGIN_UNRECORDED, existing_conf=None,
                 new_ms, conf, spread_ms=0.0, agree=False, flags=(), status="ok",
                 fingerprint=None, accept=ACCEPT_CONF) -> WriteDecision:
    """Apply the A9 table.

    existing_ms: current song.ini value, None if the key is absent (0 counts as unset).
    existing_origin: "v2" only if video_meta.json records this exact value.
    existing_conf: confidence recorded with a v2 value.
    agree: X, the independent method-B cross-check agrees within 30 ms.
    fingerprint: "match" | "uncertain" | "different" | None (not available).
    """
    flags = tuple(flags or ())
    zero = existing_ms == 0
    unset = existing_ms is None or zero

    def out(write, st, reason):
        return WriteDecision(write, int(round(new_ms)) if write else None, st, reason, zero)

    if status != "ok":
        return out(False, status, f"status {status}")
    if conf < accept - _EPS:
        return out(False, "low_confidence", f"conf {conf:.2f} < accept {accept:.2f}")

    if unset:
        if agree or conf >= STRONG_CONF - _EPS:
            return out(True, "written", "no existing offset")
        return out(False, "review", "no existing offset but no cross-check and conf < 0.85")

    delta = abs(new_ms - existing_ms)
    if delta <= AGREE_MS:
        return out(False, "agrees_existing", f"|N-E| {delta:.1f} ms <= 20")

    if delta <= SMALL_DELTA_MS:
        if not agree:
            return out(False, "review", "20-500 ms change without cross-check agreement")
        if spread_ms > SMALL_DELTA_MAX_SPREAD_MS:
            return out(False, "review", f"spread {spread_ms:.1f} ms > 10")
    else:
        if conf < STRONG_CONF - _EPS:
            return out(False, "review", f"|N-E| > 500 ms needs conf >= 0.85, got {conf:.2f}")
        if not agree:
            return out(False, "review", "|N-E| > 500 ms without cross-check agreement")
        if fingerprint == "different":
            return out(False, "review", "fingerprint says different audio")
        if flags:
            return out(False, "review", f"flags present: {', '.join(flags)}")

    if existing_origin == ORIGIN_V2:
        old = existing_conf if existing_conf is not None else 1.0
        if conf < old + V2_CONF_MARGIN - _EPS:
            return out(False, "review", f"conf {conf:.2f} < previous v2 conf {old:.2f} + 0.05")

    return out(True, "written", f"change of {delta:.1f} ms passes A9")
