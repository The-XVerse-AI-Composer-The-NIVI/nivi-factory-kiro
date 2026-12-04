"""v0.28.5: one final verdict per system test for the H2 pack (REQ-002: rows never run were listed as "pass", and the
trace took SYS-T-07 "fail" from the B13 bench although it PASSED live at B14)."""
import sys
from pathlib import Path
from types import SimpleNamespace

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phaseb  # noqa: E402


def make(tmp_path):
    sd = tmp_path / "30-system-verification" / "system-tests"
    sd.mkdir(parents=True)
    (sd / "tests.yaml").write_text(yaml.safe_dump([
        {"test": "SYS-T-01", "sys": ["SYS-01"], "live": True, "script": "a.sh"},
        {"test": "SYS-T-02", "sys": ["SYS-02"], "needs_runtime": True},
        {"test": "SYS-T-05", "sys": ["SYS-09"], "script": "b.sh"},
        {"test": "SYS-T-07", "sys": ["SYS-03"], "studio": True, "script": "c.sh"}]))
    run = tmp_path / "30-system-verification" / "runs" / "R1" / "results"
    run.mkdir(parents=True)
    (run / "summary.yaml").write_text(yaml.safe_dump([
        {"test": "SYS-T-07", "sys": ["SYS-03"], "pass": False, "not_run": "bench: no Studio"},
        {"test": "SYS-T-05", "sys": ["SYS-09"], "pass": True}]))
    st = {"runs": {"system": [{"run": "R1", "pass": True}]},
          "runtime": {"status": "pass", "scenarios": {"SYS-T-07": "PASS"}, "system_rows": {"SYS-T-01": "PASS"}}}
    return SimpleNamespace(st=st, ws=tmp_path)


def test_b14_wins_and_not_run_stays_not_run(tmp_path):
    v = phaseb.system_verdicts(make(tmp_path))
    assert v["SYS-T-07"]["verdict"] == "PASS" and v["SYS-T-07"]["where"] == "B14 live"
    assert v["SYS-T-01"]["verdict"] == "PASS" and v["SYS-T-01"]["where"] == "B14 system row"
    assert v["SYS-T-05"]["where"] == "B13 bench"
    assert v["SYS-T-02"]["verdict"].startswith("NOT RUN") and v["SYS-T-02"]["sys"] == ["SYS-02"]


def test_b13_not_run_without_b14_is_not_a_fail(tmp_path):
    r = make(tmp_path)
    r.st["runtime"] = {}
    v = phaseb.system_verdicts(r)
    assert v["SYS-T-07"]["verdict"] == "NOT RUN (bench: no Studio)"


def test_script_evidence_verdict_counts_and_b14_still_wins(tmp_path):
    import json as _j
    sd = tmp_path / "30-system-verification" / "system-tests"
    (sd.parent / "evidence" / "E2").mkdir(parents=True)
    sd.mkdir(parents=True)
    (sd / "tests.yaml").write_text("- {test: SYS-T-02, sys: [SYS-02], needs_runtime: true, script: T.sh, bench: sia,"
                                   " evidence: ../evidence/E2}\n- {test: SYS-T-07, sys: [SYS-03], evidence: ../evidence/E2}\n")
    (sd.parent / "evidence" / "E2" / "delta.json").write_text(_j.dumps({"verdict": "PASS"}))
    r = type("R", (), {"ws": tmp_path, "st": {"runs": {}, "runtime": {"scenarios": {"SYS-T-07": "FAIL"}}}})()
    v = phaseb.system_verdicts(r)
    assert v["SYS-T-02"]["verdict"] == "PASS" and v["SYS-T-02"]["where"].startswith("script T.sh")
    assert v["SYS-T-07"]["verdict"] == "FAIL" and v["SYS-T-07"]["where"] == "B14 live"


def test_ecu_references_accept_path_strings(monkeypatch, tmp_path):
    (tmp_path / "k").mkdir()
    monkeypatch.setattr(phaseb, "HOME", tmp_path)
    monkeypatch.setattr(phaseb, "CFG", {"liverun": {"ecu_runtime": {"e": {"references": ["k", {"path": "k", "what": "w"},
                                                                                         "missing"]}}}})
    refs, _ = phaseb.ecu_references("e")
    assert [(r.name, w) for r, w in refs] == [("k", ""), ("k", "w")]


def test_live_evidence_counts_a_bench_scenario_by_its_script_verdict(tmp_path, monkeypatch):
    """0.31.2 (REQ-002 H2 v1.1): SYS-T-02 is a §13 bench row (replay, no CARLA); its PASSING SIA script verdict covers
    it, a missing or failing one does not."""
    import json
    import criteria
    r = make(tmp_path)
    sd = tmp_path / "30-system-verification" / "system-tests"
    rows = yaml.safe_load((sd / "tests.yaml").read_text())
    rows[1] = {"test": "SYS-T-02", "sys": ["SYS-02"], "script": "T.sh", "bench": "sia", "evidence": "../ev/T02"}
    (sd / "tests.yaml").write_text(yaml.safe_dump(rows))
    ev = tmp_path / "30-system-verification" / "ev" / "T02"
    ev.mkdir(parents=True)
    r.uc_file = tmp_path / "UC.md"
    r.st["runtime"]["release_candidate"] = {"repo": "abc"}
    monkeypatch.setattr(criteria, "uc_facts", lambda f: {"criteria": [{"scenario": "SYS-T-02"}, {"scenario": "SYS-T-07"}]})
    monkeypatch.setattr(criteria, "scenario_of", lambda k, want: k)
    monkeypatch.setattr(phaseb, "rc_shas", lambda r: {"repo": "abc123"})
    (ev / "verdict.json").write_text(json.dumps({"verdict": "FAIL: x"}))
    assert any("SYS-T-02" in g for g in phaseb.live_evidence(r)[1])
    (ev / "verdict.json").write_text(json.dumps({"verdict": "PASS"}))
    head, gaps = phaseb.live_evidence(r)
    assert not any("SYS-T-02" in g for g in gaps) and "SYS-T-02 on its bench" in head
