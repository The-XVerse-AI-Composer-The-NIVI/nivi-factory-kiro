#!/usr/bin/env python3
"""P-005 part B: real-environment smoke of the hpc card (hpc_smoke.py), its operational scripts (hpc_release.py) and
the B13 wiring in phaseb.py. No Docker, no Studio, no LLM: log evaluation on inline fixture texts."""
import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import hpc_release  # noqa: E402
import hpc_smoke  # noqa: E402

BRIDGE_OK = """\
[info] Instantiating routing manager [Host].
[info] set_multicast_option: join successful
[info] S2Z Service 0xbb8 (3000).1 is available
[info] SUBSCRIBE(0101): [0bb8.0001.0001:ffff:0]
[info] REMOTE SUBSCRIBE(0000): [1234.0001.0001] from 172.31.42.20:30501 unreliable was accepted
"""
ECU_OK = {"vsomeip": "[info] OFFER(1001): [0bb8.0001:1.0]\n", "cruise_control": "cc up\n"}


def st(rows, prefix):
    return next(r[0] for r in rows if r[1].startswith(prefix))


class T_Evaluate(unittest.TestCase):
    def test_pass_case(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK, ECU_OK, True)
        self.assertEqual(hpc_smoke.verdict(rows), "PASS", rows)
        self.assertEqual(st(rows, "Zenoh -> SOME/IP"), "SKIP")       # no private router: not a failure

    def test_unhealthy_runner(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK, ECU_OK, False, "no pidin")
        self.assertEqual(st(rows, "runner health"), "FAIL")
        self.assertEqual(hpc_smoke.verdict(rows), "FAIL")

    def test_no_routing_host_loop(self):
        log = BRIDGE_OK.replace("Instantiating routing manager [Host].", "") + \
            "Couldn't connect to: /tmp/vsomeip-0 (No such file)\n" * 3
        rows = hpc_smoke.evaluate(log, ECU_OK, True)
        self.assertEqual(st(rows, "bridge is the vsomeip routing host"), "FAIL")
        self.assertIn("3 reconnects", next(r[2] for r in rows if r[1].startswith("bridge is the vsomeip")))

    def test_loop_fails_even_with_host_line(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK + "Couldn't connect to: /tmp/vsomeip-0\n", ECU_OK, True)
        self.assertEqual(st(rows, "bridge is the vsomeip routing host"), "FAIL")

    def test_no_multicast_join(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK.replace("join successful", ""), ECU_OK, True)
        self.assertEqual(st(rows, "bridge joined the SD multicast"), "FAIL")

    def test_no_offer(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK.replace("S2Z Service 0xbb8 (3000).1 is available", ""), ECU_OK, True)
        self.assertEqual(st(rows, "ECU offer 0x0BB8"), "FAIL")
        self.assertFalse(hpc_smoke.sd_seen(BRIDGE_OK.replace("is available", "")))
        self.assertTrue(hpc_smoke.sd_seen(BRIDGE_OK))

    def test_major_mismatch_in_ecu_log(self):
        ecu = {**ECU_OK, "vsomeip": "[error] Requested major version:[0] in subscription to service: [0bb8.0001] "
                                    "does not match with services major version:[1]\n"}
        rows = hpc_smoke.evaluate(BRIDGE_OK, ecu, True)
        self.assertEqual(st(rows, "bridge subscription to 0x0BB8"), "FAIL")
        self.assertIn("vsomeip", next(r[2] for r in rows if r[1].startswith("bridge subscription")))

    def test_no_bridge_subscription(self):
        rows = hpc_smoke.evaluate(BRIDGE_OK.replace("SUBSCRIBE(0101): [0bb8", "x"), ECU_OK, True)
        self.assertEqual(st(rows, "bridge subscription to 0x0BB8"), "FAIL")

    def test_ecu_subscription_missing_or_rejected(self):
        no = "\n".join(ln for ln in BRIDGE_OK.splitlines() if "REMOTE" not in ln)
        self.assertEqual(st(hpc_smoke.evaluate(no, ECU_OK, True), "ECU subscription to 0x1234"), "FAIL")
        rej = BRIDGE_OK.replace("was accepted", "was not accepted")
        self.assertEqual(st(hpc_smoke.evaluate(rej, ECU_OK, True), "ECU subscription to 0x1234"), "FAIL")

    def test_zenoh_rows(self):
        z = {"published": True, "detail": ""}
        ok = BRIDGE_OK + "Forwarding Zenoh vcu/control/cc_engage_sts -> SOME/IP 0x1234\nForwarding SOME/IP -> Zenoh x\n"
        rows = hpc_smoke.evaluate(ok, ECU_OK, True, zenoh=z)
        self.assertEqual(st(rows, "Zenoh -> SOME/IP"), "OK")
        self.assertEqual(st(rows, "SOME/IP -> Zenoh"), "OK")
        rows = hpc_smoke.evaluate(BRIDGE_OK, ECU_OK, True, zenoh=z)
        self.assertEqual(st(rows, "Zenoh -> SOME/IP"), "FAIL")
        self.assertEqual(st(rows, "SOME/IP -> Zenoh"), "SKIP")              # informational only
        rows = hpc_smoke.evaluate(BRIDGE_OK, ECU_OK, True, zenoh={"published": False, "detail": "REST put failed"})
        self.assertEqual(st(rows, "Zenoh -> SOME/IP"), "SKIP")


class T_Release(unittest.TestCase):
    def make(self, d, names=hpc_release.REQUIRED, key_mode=0o400):
        for n in names:
            (d / n).write_bytes(b"x" + n.encode())
        if (d / "id_ed25519").exists():
            os.chmod(d / "id_ed25519", key_mode)

    def test_complete_folder(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(Path(t))
            self.assertEqual(hpc_release.release_problems(t), [])

    def test_missing_files(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(Path(t), names=("qnx.ifs", "id_ed25519"))           # D1: only the ifs (and the key)
            probs = hpc_release.release_problems(t)
            for n in ("disk-qemu.vmdk", "disk-qemu", "manifest.txt"):
                self.assertIn(f"missing {n}", probs)

    def test_key_mode(self):
        with tempfile.TemporaryDirectory() as t:
            self.make(Path(t), key_mode=0o644)
            self.assertTrue(any("mode 644" in p for p in hpc_release.release_problems(t)))
            self.assertEqual(hpc_release.release_problems(t, check_mode=False), [])

    def test_digest_mismatch(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            self.make(d)
            (d / hpc_release.DIGESTS).write_text(f"{hpc_release.sha256(d / 'qnx.ifs')}  qnx.ifs\n{'0' * 64}  disk-qemu\n")
            self.assertEqual(hpc_release.release_problems(d), ["disk-qemu: sha256 differs from release.sha256"])

    def test_not_a_folder(self):
        self.assertTrue(hpc_release.release_problems("/nonexistent/p005")[0].endswith("not a folder"))

    def test_archive_name(self):
        n = hpc_release.archive_name({"qnx_digest": "sha256:8397a4a611730ae1cfda"}, "20261114-150000")
        self.assertEqual(n, "hpc-enrolment-8397a4a61173-20261114-150000.json.archived")


class T_ReleaseReview(unittest.TestCase):
    """P-005 review #3 / #9."""

    def test_retire_needs_every_retirement_verified(self):
        ok = '{"inspections": [], "retirements": [{"retirement": "verified"}, {"retirement": "verified"}]}'
        self.assertEqual(hpc_release.retire_verified("log line\n" + ok), (True, ""))
        unv = '{"retirements": [{"retirement": "verified"}, {"retirement": "unverified"}]}'
        self.assertEqual(hpc_release.retire_verified(unv), (False, "retirement unverified"))
        self.assertFalse(hpc_release.retire_verified("unverified")[0])            # no JSON: never a substring match
        self.assertFalse(hpc_release.retire_verified('{"retirements": []}')[0])

    def test_failed_enrol_moves_new_record_aside_and_restores_old(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            rec, arch = d / hpc_release.RECORD, d / "hpc-enrolment-old.json.archived"
            arch.write_text('{"qnx_digest": "old"}')
            rec.write_text('{"qnx_digest": "new-but-wrong"}')
            msg = hpc_release.undo_enrol(rec, arch)
            self.assertEqual(rec.read_text(), '{"qnx_digest": "old"}')
            aside = list(d.glob(hpc_release.RECORD + ".failed-*"))
            self.assertEqual(len(aside), 1)
            self.assertEqual(aside[0].read_text(), '{"qnx_digest": "new-but-wrong"}')
            self.assertIn("moved aside", msg)
            self.assertIn("old record was restored", msg)

    def test_failed_enrol_without_new_record(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            rec, arch = d / hpc_release.RECORD, d / "a.json.archived"
            arch.write_text("{}")
            msg = hpc_release.undo_enrol(rec, arch)
            self.assertTrue(rec.exists())
            self.assertIn("enrol wrote no new record", msg)
            self.assertIn("NOT enrolled", hpc_release.undo_enrol(d / "x.json", None))


class T_Applied(unittest.TestCase):
    def test_applied_appends_one_line(self):
        with tempfile.TemporaryDirectory() as t:
            p = hpc_release.applied("hpc", "RELEASED a -> b", home=t)
            hpc_release.applied("hpc", "RE-ENROLLED b", home=t)
            self.assertEqual(p, Path(t) / "patches/hpc/APPLIED")
            lines = p.read_text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertRegex(lines[0], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d RELEASED a -> b$")

    def test_dry_run_logs_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            ws, home, tryout = Path(t) / "ws", Path(t) / "home", Path(t) / "tryout"
            src = tryout / "hpc/vecu/hpc/build"
            src.mkdir(parents=True)
            T_Release().make(src)
            old_h, old_t = os.environ.get("NIVI_HOME"), hpc_release.nivi_paths.TRYOUT
            os.environ["NIVI_HOME"], hpc_release.nivi_paths.TRYOUT = str(home), tryout
            try:
                rc = hpc_release.main(["release", "--feature", "hpc", "--sha", "abc1234", "--ws", str(ws), "--dry-run"])
                self.assertEqual(rc, 0)
                self.assertFalse((ws / "private/hpc-release/abc1234").exists())
                self.assertFalse((home / "patches/hpc/APPLIED").exists())
                rc = hpc_release.main(["release", "--feature", "hpc", "--sha", "abc1234", "--ws", str(ws)])
                self.assertEqual(rc, 0)
                rel = ws / "private/hpc-release/abc1234"
                self.assertEqual(hpc_release.release_problems(rel), [])
                self.assertTrue((rel / hpc_release.DIGESTS).is_file())
                self.assertIn("RELEASED hpc image folder", (home / "patches/hpc/APPLIED").read_text())
                self.assertEqual(hpc_release.main(["release", "--feature", "hpc", "--sha", "abc1234", "--ws", str(ws)]),
                                 2)                                          # never overwritten
            finally:
                os.environ.pop("NIVI_HOME") if old_h is None else os.environ.__setitem__("NIVI_HOME", old_h)
                hpc_release.nivi_paths.TRYOUT = old_t
                for f in (ws / "private/hpc-release").rglob("*") if (ws / "private/hpc-release").exists() else []:
                    os.chmod(f, 0o755 if f.is_dir() else 0o644)
                if (ws / "private/hpc-release/abc1234").exists():
                    os.chmod(ws / "private/hpc-release/abc1234", 0o755)


class StubRun:
    """A minimal phaseb Run: a decision store that pops, a log list, the st dict and save()."""

    def __init__(self, ws, decisions=None):
        self.ws, self.req, self.feature = Path(ws), "REQ-T", "feat"
        self.st = {"decisions": dict(decisions or {})}
        self.logs, self.saves = [], 0

    def decision(self, node):
        return self.st["decisions"].pop(node, None)

    def log(self, msg):
        self.logs.append(msg)

    def save(self):
        self.saves += 1


class T_RuntimeSmoke(unittest.TestCase):
    """P-005 review #1/#5/#6/#11: runtime_smoke / b13_smoke behaviour with a stub run and a mocked sh / studio_busy."""

    def setUp(self):
        import json
        import subprocess
        import phaseb
        self.pb, self.json, self.sp = phaseb, json, subprocess
        self.td = tempfile.TemporaryDirectory()
        t = Path(self.td.name)
        self.ws = t / "spec"
        (self.ws / "30-system-verification").mkdir(parents=True)
        self.rc = self.ws / "30-system-verification" / "deployed-rc.json"
        self.rc.write_text('{"ok": true}')
        self.rec = t / "studio-data" / "hpc-enrolment.json"
        self.rec.parent.mkdir()
        self.rec.write_text('{"qnx_digest": "sha256:aaaa"}')
        os.utime(self.rc, (1000, 1000))                 # RC deployed first, then enrolled (newer record)
        self.calls, self.result = [], None
        self.saved = {k: getattr(phaseb, k) for k in ("sh", "studio_busy", "smoke_applies", "enrolment_record")}
        phaseb.studio_busy = lambda: ""
        phaseb.smoke_applies = lambda r: True
        phaseb.enrolment_record = lambda: self.rec
        phaseb.sh = self.fake_sh

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(self.pb, k, v)
        self.td.cleanup()

    def fake_sh(self, cmd, timeout=None, **kw):
        self.calls.append((list(map(str, cmd)), timeout))
        if str(cmd[0]) == "docker":
            return self.sp.CompletedProcess(cmd, 0, "", "")
        return self.result

    def smoke_calls(self):
        return [c for c, _ in self.calls if any(x.endswith("hpc_smoke.py") for x in c)]

    def res(self, rc, obj=None, stderr=""):
        self.result = self.sp.CompletedProcess([], rc, self.json.dumps(obj) + "\n" if obj else "", stderr)

    def run_smoke(self, r):
        try:
            self.pb.runtime_smoke(r)
        except self.pb.Human as h:
            return h
        return None

    def test_skip_once_records_not_run_and_never_smokes(self):
        r = StubRun(self.ws, {"B14-smoke": self.pb.SMOKE_SKIP})
        self.assertIsNone(self.run_smoke(r))
        self.assertEqual(r.st["runtime_smoke"]["not_run"], "skipped by the PO")
        self.assertEqual(self.smoke_calls(), [])
        self.assertEqual(r.st["decisions"], {})                     # the answer was read once
        self.assertIsNone(self.run_smoke(r))                        # same key: done, still no smoke
        self.assertEqual(self.smoke_calls(), [])

    def test_b13_skip_answer_is_read_once_and_skips(self):
        r = StubRun(self.ws, {"B13-smoke": self.pb.SMOKE_SKIP})      # finding 1: was consumed twice -> loop
        self.assertIsNone(self.run_smoke(r))
        self.assertEqual(r.st["runtime_smoke"]["not_run"], "skipped by the PO")
        self.assertEqual(self.smoke_calls(), [])

    def test_pass_recorded(self):
        self.res(0, {"verdict": "PASS", "rows": [], "out": "x"})
        r = StubRun(self.ws)
        self.assertIsNone(self.run_smoke(r))
        self.assertTrue(r.st["runtime_smoke"]["pass"])
        self.assertIsNone(r.st["runtime_smoke"]["not_run"])
        self.assertEqual(self.calls[0][1], self.pb.SMOKE_TIMEOUT_S)
        self.assertGreater(self.pb.SMOKE_TIMEOUT_S, __import__("hpc_smoke").TOTAL_S + __import__("hpc_smoke").CLEANUP_S)

    def test_fail_raises_b13_smoke(self):
        self.res(1, {"verdict": "FAIL", "rows": [["FAIL", "runner health", "not healthy"]]})
        h = self.run_smoke(StubRun(self.ws))
        self.assertEqual(h.node, "B13-smoke")
        self.assertEqual(h.options, ["Retry", self.pb.SMOKE_SKIP, "Stop here"])
        self.assertIn("runner health: not healthy", h.question)

    def test_not_run_exit3_raises_b14_smoke(self):
        self.res(3, {"verdict": "NOT RUN", "reason": "container(s) hpc-qnx-runner exist", "rows": []})
        r = StubRun(self.ws)
        h = self.run_smoke(r)
        self.assertEqual(h.node, "B14-smoke")
        self.assertIn("NOT RUN", h.question)
        self.assertNotIn("runtime_smoke", r.st)                     # never stored as not run silently

    def test_timeout_removes_containers_and_raises(self):
        self.res(124, stderr="\nTIMEOUT: NIVI sh() stopped the command after 1500 s\n")
        r = StubRun(self.ws)
        h = self.run_smoke(r)
        self.assertEqual(h.node, "B14-smoke")
        self.assertIn("timed out", h.question)
        rm = [c for c, _ in self.calls if c[0] == "docker"]
        self.assertEqual(rm, [["docker", "rm", "-f", "hpc-qnx-runner"], ["docker", "rm", "-f", "hpc-someip-bridge"]])
        self.assertEqual(self.pb.SMOKE_CONTAINERS, (__import__("hpc_smoke").RUNNER, __import__("hpc_smoke").BRIDGE))
        self.assertNotIn("runtime_smoke", r.st)

    def test_timeout_stops_recorded_private_zenohd_only(self):
        import subprocess as sp
        dummy = sp.Popen(["sleep", "30"])                          # not a zenohd: must not be killed
        try:
            out = Path(self.td.name) / "out"
            out.mkdir()
            (out / "zenohd.pid").write_text(f"{dummy.pid}\n")
            did = self.pb.smoke_cleanup(StubRun(self.ws), out)
            self.assertIsNone(dummy.poll())
            self.assertFalse(any("zenohd" in x and "stopped" in x for x in did))
        finally:
            dummy.kill()

    def test_timeout_stops_recorded_private_zenohd(self):
        import subprocess as sp
        bindir = Path(self.td.name) / "bin"
        bindir.mkdir()
        (bindir / "zenohd").symlink_to("/bin/sleep")
        z = sp.Popen([str(bindir / "zenohd"), "30"])
        try:
            out = Path(self.td.name) / "out2"
            out.mkdir()
            (out / "zenohd.pid").write_text(f"{z.pid}\n")
            did = self.pb.smoke_cleanup(StubRun(self.ws), out)
            self.assertIn(f"private zenohd {z.pid} stopped", did)
            self.assertIsNotNone(z.wait(5))
        finally:
            z.kill()

    def test_enrolled_digest_mismatch_raises_b14_smoke(self):
        self.rc.write_text('{"ok": true, "qnx_digest": "sha256:bbbb"}')
        os.utime(self.rc, (1000, 1000))
        h = self.run_smoke(StubRun(self.ws))
        self.assertEqual(h.node, "B14-smoke")
        self.assertIn("hpc_release.py release + enrol", h.question)
        self.assertEqual(self.smoke_calls(), [])

    def test_enrolment_older_than_rc_raises_b14_smoke(self):
        os.utime(self.rec, (500, 500))
        h = self.run_smoke(StubRun(self.ws))
        self.assertEqual(h.node, "B14-smoke")
        self.assertIn("older than the deployed release candidate", h.question)

    def test_key_changes_with_enrolled_digest(self):
        self.res(0, {"verdict": "PASS", "rows": []})
        r = StubRun(self.ws)
        self.run_smoke(r)
        self.run_smoke(r)
        self.assertEqual(len(self.smoke_calls()), 1)               # same RC + image: once
        self.rec.write_text('{"qnx_digest": "sha256:cccc"}')        # re-enrolled: smoke again
        self.run_smoke(r)
        self.assertEqual(len(self.smoke_calls()), 2)

    def test_studio_busy_raises_b14_smoke(self):
        self.pb.studio_busy = lambda: "port 8881 is in use"
        h = self.run_smoke(StubRun(self.ws))
        self.assertEqual(h.node, "B14-smoke")
        self.assertEqual(self.smoke_calls(), [])


class T_PhasebWiring(unittest.TestCase):
    SRC = (SCRIPTS / "phaseb.py").read_text()

    def fn(self, name):
        tree = ast.parse(self.SRC)
        n = next(x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef) and x.name == name)
        return ast.get_source_segment(self.SRC, n)

    def test_order_in_b14(self):
        # the smoke runs in B14 after the release candidate is deployed, before the ECU health gate and the drive
        self.assertNotIn("b13_smoke(", self.fn("step_system"))
        rt = self.fn("step_runtime")
        self.assertLess(rt.index("rc_deploy(r)"), rt.index("runtime_smoke(r)"))
        self.assertLess(rt.index("runtime_smoke(r)"), rt.index('ecu_health_gate(r, "before the drive")'))
        never = self.SRC.split("NEVER_AUTO = (")[1].split("\n\n")[0]
        self.assertIn('"B13-smoke"', never)
        self.assertIn('"B14-smoke"', never)


class T_ArtifactReuse(unittest.TestCase):
    """P-005 (REQ-002 CR-004): B11 does not reuse an early integration run when the input artefact changed."""

    def test_reuse_key_has_artifact(self):
        src = (Path(__file__).resolve().parents[1] / "scripts" / "phaseb.py").read_text()
        self.assertIn("def input_artifact(r, h)", src)
        self.assertIn('art is not None and done.get("artifact") != art', src)
        self.assertIn('"pass": ok, "artifact": art,', src)

    def test_input_artifact_digest(self):
        import tempfile, types, hashlib
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import phaseb, nivi_paths
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "feat" / ".qnx-artifacts").mkdir(parents=True)
            (d / "feat" / ".qnx-artifacts" / "hpc_bundle.tar").write_bytes(b"abc")
            h = d / "h.yaml"
            h.write_text('qnx_boot:\n  archive: "hpc_bundle*.tar*"\n')
            old = nivi_paths.TRYOUT
            try:
                nivi_paths.TRYOUT = d
                r = types.SimpleNamespace(feature="feat")
                self.assertEqual(phaseb.input_artifact(r, h), hashlib.sha256(b"abc").hexdigest())
                h.write_text("image: x\n")
                self.assertIsNone(phaseb.input_artifact(r, h))
            finally:
                nivi_paths.TRYOUT = old


class T_ConductorKeeper(unittest.TestCase):
    """P-005 review #4: a reused pid is never taken for the keeper (never signalled, never shown)."""

    def test_keeper_alive(self):
        import subprocess as sp
        import time
        import conductor_job as cj
        k = sp.Popen(cj.KEEPER)
        other = sp.Popen(["sleep", "86399"])
        try:
            time.sleep(0.2)
            t = cj.start_ticks(k.pid)
            self.assertTrue(cj.keeper_alive(k.pid, t))
            self.assertTrue(cj.keeper_alive(k.pid))
            self.assertFalse(cj.keeper_alive(k.pid, t + 1))               # same pid, other start time: reused
            self.assertFalse(cj.keeper_alive(other.pid))                  # another process
            self.assertFalse(cj.keeper_alive(os.getpid()))
        finally:
            k.kill(); other.kill(); k.wait(); other.wait()
        self.assertFalse(cj.keeper_alive(k.pid, t))

    def test_board_uses_the_same_check(self):
        src = (SCRIPTS / "nivi-board.py").read_text()
        self.assertIn("conductor_job_mod.keeper_alive(", src)


class T_ConductorJob(unittest.TestCase):
    def test_helper_and_brief(self):
        root = Path(__file__).resolve().parents[1]
        src = (root / "scripts" / "conductor_job.py").read_text()
        for k in ('"start", "step", "done"', "conductor.json", "CONDUCTOR", "start_new_session=True"):
            self.assertIn(k, src)
        self.assertIn("conductor_job.py start", (root / "claude" / "commands" / "nivi.md").read_text())


if __name__ == "__main__":
    unittest.main()
