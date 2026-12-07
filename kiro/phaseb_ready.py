#!/usr/bin/env python3
"""Kiro edition: can Phase B run LIVE on this PC (Kiro host + a real X-Verse), or only as a replay?

  python3 kiro/phaseb_ready.py          checklist; exit 0 = live Phase B possible, 1 = use /nivi replay

Live Phase B needs what the recorded runs had: the new X-Verse workspace (autoverse install, Studio), Docker, CARLA
0.9.15 for the live run, QNX SDP 8.0 for a QNX ECU, and here Kiro CLI (logged in) as the LLM host. Paths come from
config.yaml / config.local.yaml / NIVI_<KEY> env (scripts/nivi_paths.py), so point them at your own X-Verse.
"""
import shutil
import subprocess
import sys
from pathlib import Path

NIVI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NIVI / "scripts"))
import llm_host  # noqa: E402
import nivi_paths  # noqa: E402


def run(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def main():
    cfg = nivi_paths.config()
    qnx = Path(str(cfg.get("qnx_sdp") or "~/qnx800")).expanduser()
    checks = [
        ("Kiro CLI on PATH (LLM host)", llm_host.available(), "install Kiro CLI, then `kiro-cli login`"),
        ("Kiro CLI logged in", llm_host.available() and run([llm_host.KIRO_BIN, "whoami"]),
         "`kiro-cli login` (or KIRO_API_KEY)"),
        ("Docker daemon", shutil.which("docker") is not None and run(["docker", "info"]), "install / start Docker"),
        ("X-Verse workspace (VNEXT_WS)", nivi_paths.VNEXT_WS.is_dir(), f"set NIVI_VNEXT_WS (now {nivi_paths.VNEXT_WS})"),
        ("X-Verse autoverse install", nivi_paths.AUTOVERSE.is_dir(), f"set NIVI_AUTOVERSE (now {nivi_paths.AUTOVERSE})"),
        ("QNX SDP 8.0 (only for a QNX ECU, e.g. REQ-002 HPC)", qnx.is_dir(), f"install QNX SDP 8.0 at {qnx}"),
    ]
    need = 5      # the QNX row is optional
    for i, (what, ok, fix) in enumerate(checks):
        print(f"  {'OK ' if ok else 'NO '} {what}" + ("" if ok else f"  -> {fix}") + ("" if i < need else "  (optional)"))
    live = all(ok for _, ok, _ in checks[:need])
    print("\nLive Phase B on Kiro: " + ("possible: `python3 scripts/phaseb.py start REQ --host kiro`" if live else
                                       "not on this PC; use `/nivi replay` (the recorded runs)"))
    return 0 if live else 1


if __name__ == "__main__":
    sys.exit(main())
