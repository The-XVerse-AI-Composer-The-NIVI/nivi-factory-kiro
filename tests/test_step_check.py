"""v0.28.1 (REQ-002 PR-009): `step` = each event of `by` moves `key` by exactly its value (SYS-03 delta once)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from criteria import evaluate  # noqa: E402

E = {"key": "t", "check": "step", "by": "d", "tol": 0.1}


def series(pts):
    return [{"t": t, "v": str(v)} for t, v in pts]


def test_once_per_event_passes_from_any_engage_speed():
    tgt = series([(0, 43.4), (1.05, 48.4), (2, 48.4), (3.05, 43.4)])
    d = series([(1.0, 5), (1.1, 0), (3.0, -5), (3.1, 0)])
    assert evaluate(E, tgt, 0, 5, {}, d)[0] == "PASS"


def test_event_applied_three_times_fails():
    tgt = series([(0, 43.4), (1.02, 48.4), (1.05, 53.4), (1.08, 58.4)])
    d = series([(1.0, 5), (1.1, 0)])
    v, ev = evaluate(E, tgt, 0, 5, {}, d)
    assert v == "FAIL" and "+15" in ev


def test_event_while_disengaged_is_ignored():
    tgt = series([(0, 0), (2, 0)])
    d = series([(1.0, 5), (1.1, 0)])
    assert evaluate(E, tgt, 0, 5, {}, d)[0] == "NO DATA"
