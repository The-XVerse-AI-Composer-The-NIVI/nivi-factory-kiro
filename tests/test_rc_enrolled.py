"""v0.28.2: a VM image installed by enrolment counts as the release candidate's install (REQ-002 B14 preflight)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rcdeploy  # noqa: E402


def test_enrolment_is_install_and_later_enrolment_replaces(tmp_path, monkeypatch):
    monkeypatch.setattr(rcdeploy, "HOME", tmp_path)
    f = tmp_path / "patches" / "hpc" / "APPLIED"
    f.parent.mkdir(parents=True)
    f.write_text("t RE-ENROLLED hpc on /ws/private/hpc-release/7dc4afe-cr004 (qnx sha256:8d…)\n")
    assert rcdeploy.installed_at("hpc", "7dc4afefc5ed")
    f.write_text(f.read_text() + "t RE-ENROLLED hpc on /ws/private/hpc-release/1234567 (qnx sha256:aa…)\n")
    assert not rcdeploy.installed_at("hpc", "7dc4afefc5ed")


def test_apk_install_still_counts(tmp_path, monkeypatch):
    monkeypatch.setattr(rcdeploy, "HOME", tmp_path)
    f = tmp_path / "patches" / "x" / "APPLIED"
    f.parent.mkdir(parents=True)
    f.write_text("t apk abcdef1 installed on localhost:6520\n")
    assert rcdeploy.installed_at("x", "abcdef123")
