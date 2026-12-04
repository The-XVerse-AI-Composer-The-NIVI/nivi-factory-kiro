"""P-005 part C (2026-11-14): liverun under X-Verse Studio. Pure functions only: no Docker, no Zenoh, no adb.

Studio-mode stack selection (card in use), the hpc health rows from a fixture pidin / docker health, the cuttlefish
display list, and the manual-driver (pygame) detection of the auto-driver.
"""
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

LIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LIVE / "scripts"))
import liverun  # noqa: E402
import liverun_drive  # noqa: E402

FC = yaml.safe_load((LIVE / "config.yaml").read_text())["liverun"]
UC002 = ["hpc", "xverse-studio", "vcu", "xcom-gateway", "carla-sim", "aaos-cluster"]

# real format of the X-Verse cuttlefish (2026-11-14)
DUMPSYS = '''Display 4619827353912518656 (HWC display 0): port=0 pnpId=GGL screenPartStatus=UNSUPPORTED displayName="CrosvmDisplay"
Display 4619827353912518657 (HWC display 1): port=1 pnpId=GGL screenPartStatus=UNSUPPORTED displayName="CrosvmDisplay"
Display 11529215050362384532 (Virtual display): displayName="Cluster-App-VD" uniqueId="virtual:android.car.cluster,10063,Cluster-App-VD,0"
'''
PIDIN = '''     pid tid name               prio STATE       Blocked
       1   1 proc/boot/procnto-smp-instr  0f READY
  20498   1 usr/bin/someipd     10r RECEIVE     1
  20499   1 usr/bin/gatewayd    10r RECEIVE     1
  20500   1 opt/score/bin/cruise_control 10r NANOSLEEP
'''


class StudioStack(unittest.TestCase):
    def test_hpc_card_for_uc002_when_nothing_runs(self):
        st = liverun.studio_stack(UC002, FC)
        self.assertEqual(st["card"], "hpc")
        self.assertEqual(st["containers"][:2], ["hpc-qnx-runner", "hpc-someip-bridge"])
        self.assertIn("cuttlefish-orchestration-cont", st["containers"], "a non-launcher UC ECU keeps its container")
        for legacy in ("bridge-e2e", "autoverse-zenoh-router", "docker_setup-adas_score-1"):
            self.assertNotIn(legacy, st["containers"])
        self.assertEqual(st["processes"][0], "zenohd")
        self.assertIn("vcu_zenoh/src/main.py", st["processes"])
        self.assertNotIn("run_autoverse.py", st["processes"])
        # P-005 review #10: the card's ECUs + the UC's other non-launcher ECUs (ecu_health keeps those with a health block)
        self.assertEqual(st["health_ecus"], ["hpc", "aaos-cluster"])

    def test_the_running_card_wins(self):
        st = liverun.studio_stack(UC002, FC, running={"docker_setup-adas_score-1", "bridge-e2e",
                                                      "cuttlefish-orchestration-cont"})
        self.assertEqual((st["card"], st["health_ecus"]), ("linux", ["score-adas", "aaos-cluster"]))
        self.assertIn("bridge-e2e", st["containers"])
        st = liverun.studio_stack(UC002, FC, running={"hpc-qnx-runner", "hpc-someip-bridge", "bridge-e2e"})
        self.assertEqual(st["card"], "hpc", "only a card whose containers ALL run counts as in use")

    def test_legacy_health_skips_studio_only_and_studio_limits_to_the_card(self):
        calls = []

        def fake_sh(*cmd, timeout=20):
            calls.append(cmd)
            out = ""
            if cmd[:2] == ("docker", "inspect") and "{{.State.Running}} {{.State.StartedAt}}" in cmd:
                out = "true 2026-11-14T10:00:00.000000Z"
            elif cmd[:2] == ("docker", "inspect"):
                out = "healthy\n"
            elif cmd[:2] == ("docker", "exec") and "cat" in cmd:
                out = PIDIN
            return subprocess.CompletedProcess(cmd, 0, out, "")
        old_sh, old_fc = liverun.sh, liverun.factory_cfg
        try:
            liverun.sh, liverun.factory_cfg = fake_sh, lambda: FC
            legacy = liverun.ecu_health(min_up=0)
            self.assertFalse(any("hpc" in w for _, w, _ in legacy), "legacy mode never checks the Studio-only hpc")
            rows = liverun.ecu_health(min_up=0, ecus=["hpc"], studio=True)
            self.assertTrue(rows and all(ok for ok, _, _ in rows), rows)
            self.assertTrue(any("docker health healthy" in w for _, w, _ in rows))
            self.assertTrue(any("PVM processes someipd, gatewayd, cruise_control" in w for _, w, _ in rows))
            self.assertFalse(any("score-adas" in w for _, w, _ in rows))
        finally:
            liverun.sh, liverun.factory_cfg = old_sh, old_fc


class ReviewFixes(unittest.TestCase):
    """P-005 review #2 / #8 / #10."""

    def test_native_pygame_cards_are_not_auto_driven(self):
        for running, name in (({"hpc-qnx-runner", "hpc-someip-bridge"}, "autoverse-hpc"),
                              ({"docker_setup-adas_score-1", "bridge-e2e"}, "autoverse-platform")):
            st = liverun.studio_stack(UC002, FC, running=running)
            self.assertEqual(liverun.auto_drive_unsupported(st),
                             f"auto-drive not supported: card {name} uses the native pygame driver "
                             "(Studio offers no driver API for it)")
        self.assertEqual(liverun.auto_drive_unsupported({"card": "x", "driver": "studio-browser"}), "")
        self.assertEqual(liverun.auto_drive_unsupported(None), "")

    def test_drive_preflight_asks_for_the_auto_drive_row_and_phaseb_reads_it(self):
        src = (LIVE / "scripts" / "liverun.py").read_text()
        self.assertIn("cmd_preflight(Namespace(req=a.req, auto_drive=True))", src)
        pb = (LIVE / "scripts" / "phaseb.py").read_text()
        self.assertIn('re.search(r"auto-drive not supported: ', pb)

    def test_empty_ecu_list_fails_in_studio_mode(self):
        old_sh, old_fc = liverun.sh, liverun.factory_cfg
        try:
            liverun.sh = lambda *c, timeout=20: subprocess.CompletedProcess(c, 0, "", "")
            liverun.factory_cfg = lambda: FC
            rows = liverun.ecu_health(min_up=0, ecus=[], studio=True)
            self.assertEqual(len(rows), 1)
            self.assertFalse(rows[0][0])
            self.assertIn("at least one ECU checked", rows[0][1])
            rows = liverun.ecu_health(min_up=0, ecus=["aaos-cluster"], studio=True)    # no health block
            self.assertFalse(rows[0][0])
        finally:
            liverun.sh, liverun.factory_cfg = old_sh, old_fc

    def test_final_cruise_off_setup_error_is_caught(self):
        import ast
        src = (LIVE / "scripts" / "liverun.py").read_text()
        fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "cmd_drive")
        body = ast.get_source_segment(src, fn)
        tail = body[body.rindex("drv.cruise_off()") - 40:]
        self.assertIn("try:", tail.split("drv.cruise_off()")[0])
        self.assertIn("except SetupError as e:", tail.split("finally:")[0])


class HealthProbe(unittest.TestCase):
    HL = FC["ecu_runtime"]["hpc"]["health"]

    def test_pidin_names(self):
        self.assertEqual(liverun.pidin_names(PIDIN), ["procnto-smp-instr", "someipd", "gatewayd", "cruise_control"])
        self.assertEqual(liverun.pidin_names(""), [])

    def test_rows_healthy(self):
        rows = liverun.health_probe_rows("hpc", self.HL, "healthy", PIDIN)
        self.assertEqual([ok for ok, _, _ in rows], [True, True])

    def test_rows_unhealthy_and_missing_process(self):
        rows = liverun.health_probe_rows("hpc", self.HL, "unhealthy", PIDIN.replace("usr/bin/gatewayd", "usr/bin/x"))
        self.assertEqual([ok for ok, _, _ in rows], [False, False])
        self.assertIn("health is unhealthy", rows[0][2])
        self.assertIn("NOT RUNNING: gatewayd", rows[1][2])

    def test_rows_no_pidin(self):
        rows = liverun.health_probe_rows("hpc", self.HL, "", "")
        self.assertIn("health is none", rows[0][2])
        self.assertEqual(rows[1][2], "no pidin data")


class Displays(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(liverun.parse_displays(DUMPSYS), [("4619827353912518656", "hwc0"),
                                                           ("4619827353912518657", "hwc1"),
                                                           ("11529215050362384532", "Cluster-App-VD")])
        self.assertEqual(liverun.parse_displays(""), [])

    def test_explicit_id_keeps_its_name(self):
        old = liverun.sh
        try:
            liverun.sh = lambda *c, timeout=20: subprocess.CompletedProcess(c, 0, DUMPSYS, "")
            self.assertEqual(liverun.displays("x", "11529215050362384532"), [("11529215050362384532", "Cluster-App-VD")])
            self.assertEqual(len(liverun.displays("x")), 3)
        finally:
            liverun.sh = old

    def test_snapper_names_files_by_display(self):
        self.assertIn("-{name}.png", liverun.SNAPPER)
        self.assertNotIn("zenoh.Config()", liverun.SNAPPER + liverun.RECORDER + liverun.KEEPALIVE)


class ManualDriver(unittest.TestCase):
    def test_any_sample_before_we_publish_is_foreign(self):
        self.assertTrue(liverun_drive.manual_driver_active([9.5], [], now=10.0))
        self.assertFalse(liverun_drive.manual_driver_active([8.0], [], now=10.0), "older than the window")
        self.assertFalse(liverun_drive.manual_driver_active([], [], now=10.0))

    def test_own_frames_are_not_foreign_but_pygame_on_top_is(self):
        own = [9.0 + i * 0.05 for i in range(21)]                         # our 20 Hz
        self.assertFalse(liverun_drive.manual_driver_active(own, own, now=10.0))
        pygame = [9.0 + i / 60 for i in range(61)]                        # ~60 Hz zeros of the pygame window
        self.assertTrue(liverun_drive.manual_driver_active(sorted(own + pygame), own, now=10.0))

    def test_studio_frame(self):
        f = liverun_drive.studio_frame
        self.assertEqual(f(set()), {"throttle": 0.0, "brake": 0.0, "steer": 0.0})
        self.assertEqual(f({"w"})["throttle"], 1.0)
        self.assertEqual(f({"w", "s"}), {"throttle": 0.0, "brake": 1.0, "steer": 0.0}, "no pedal conflict: brake wins")

    def test_zenoh_client_config(self):
        seen = {}

        class Cfg:
            def insert_json5(self, k, v):
                seen[k] = v

        class Z:
            Config = Cfg
        liverun_drive.zenoh_config(Z)
        self.assertEqual(seen, {"mode": '"client"', "connect/endpoints": '["tcp/127.0.0.1:7447"]',
                                "scouting/multicast/enabled": "false"})


if __name__ == "__main__":
    unittest.main()
