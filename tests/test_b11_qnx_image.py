"""v0.28.2: B11 rebuilds the consumer's QNX image when its input archive changed (REQ-002 CR-004/CR-005)."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phaseb  # noqa: E402
import qnx_check  # noqa: E402

HY = {"qnx_boot": {"archive": "hpc_bundle*.tar*", "build": "x", "up": "x", "status": "x", "down": "x"}}


def run(st, monkeypatch, runner_up=False, rc=0):
    calls = []
    r = SimpleNamespace(st=st, feature="hpc", log=lambda m: None)
    monkeypatch.setattr(phaseb, "sh", lambda cmd, **k: subprocess.CompletedProcess(cmd, 0, "abc\n" if runner_up else "", ""))
    monkeypatch.setattr(qnx_check, "run_all", lambda *a: calls.append(a) or rc)
    return phaseb.b11_qnx_image(r, "vecu/hpc", "/c", HY, "d1" * 32, "/out"), calls, r


def test_rebuilds_when_archive_changed(monkeypatch):
    rc, calls, r = run({"qnx_image": {"vecu/hpc": {"artifact": "old", "pass": True}}}, monkeypatch)
    assert rc == 0 and len(calls) == 1 and r.st["qnx_image"]["vecu/hpc"]["artifact"] == "d1" * 32


def test_no_rebuild_when_same_archive_passed(monkeypatch):
    rc, calls, _ = run({"qnx_image": {"vecu/hpc": {"artifact": "d1" * 32, "pass": True}}}, monkeypatch)
    assert rc == 0 and calls == []


def test_fail_is_recorded_and_returned(monkeypatch):
    rc, _, r = run({}, monkeypatch, rc=1)
    assert rc == 1 and r.st["qnx_image"]["vecu/hpc"]["pass"] is False


def test_refuses_while_runner_container_is_up(monkeypatch):
    rc, calls, _ = run({}, monkeypatch, runner_up=True)
    assert rc == 1 and calls == []


def test_no_qnx_boot_is_noop(monkeypatch):
    r = SimpleNamespace(st={}, feature="hpc", log=lambda m: None)
    assert phaseb.b11_qnx_image(r, "x", "/c", {}, "d", "/o") == 0
