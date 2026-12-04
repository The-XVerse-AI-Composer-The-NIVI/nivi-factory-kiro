"""v0.28.1: crews may run `harness.py qnx` exactly when their package has a QNX harness (REQ-002 SCORE-COM block)."""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phaseb  # noqa: E402


def test_qnx_bash_follows_qnx_note(monkeypatch, tmp_path):
    h = tmp_path / "harness.yaml"
    monkeypatch.setattr(phaseb, "harness_of", lambda r, p: h)
    monkeypatch.setattr(phaseb, "clone_of", lambda r, p: tmp_path)
    r = SimpleNamespace(feature="hpc")
    h.write_text("qnx_build: {cmd: x}\n")
    assert phaseb.qnx_bash(r, {}) == [f"Bash({phaseb.SCRIPTS / 'harness.py'} qnx:*)"]
    h.write_text("build: x\n")
    assert phaseb.qnx_bash(r, {}) == []


def test_every_crew_call_uses_qnx_bash():
    src = (Path(phaseb.__file__)).read_text()
    assert src.count("*qnx_bash(r, p), *XVBENCH_BASH]") == 3
