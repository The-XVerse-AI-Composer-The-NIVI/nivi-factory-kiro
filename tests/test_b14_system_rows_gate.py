"""v0.28.4: a FAIL live system row fails B14 (REQ-002 SYS-T-01/03 were hidden behind 'pass')."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phaseb  # noqa: E402


def run(tmp_path, rt):
    return SimpleNamespace(st={"runtime": rt, "decisions": {}}, ws=tmp_path, save=lambda: None, log=lambda m: None)


def test_fail_row_raises_and_sets_status_fail(tmp_path):
    r = run(tmp_path, {"status": "pass", "system_rows": {"SYS-T-01": "FAIL", "SYS-T-02": "PASS"}})
    with pytest.raises(phaseb.Human) as e:
        phaseb.system_rows_gate(r)
    assert e.value.node == "B14-system" and "SYS-T-01" in e.value.question
    assert r.st["runtime"]["status"] == "fail"


def test_all_pass_or_accepted_passes(tmp_path):
    r = run(tmp_path, {"status": "pass", "system_rows": {"SYS-T-01": "PASS", "SYS-T-03": "NOT RUN"}})
    phaseb.system_rows_gate(r)
    r = run(tmp_path, {"status": "pass", "system_rows": {"SYS-T-01": "FAIL"}, "accepted_fail": ["SYS-T-01"]})
    phaseb.system_rows_gate(r)
    assert r.st["runtime"]["status"] == "pass"


def test_rerun_recomputes_status(tmp_path, monkeypatch):
    r = run(tmp_path, {"status": "fail", "scenarios": {"SYS-T-07": "PASS"}, "system_rows": {"SYS-T-01": "FAIL"}})
    monkeypatch.setattr(phaseb, "system_rows_live", lambda r_, got: {"SYS-T-01": "PASS"})
    assert phaseb.rerun_system_rows(r) == {"SYS-T-01": "PASS"}
    assert r.st["runtime"]["status"] == "pass"
