#!/usr/bin/env python3
"""P-005 part A: studio_preflight.py route/log parsing and someip_lint.py (REQ-002 defects D1-D4). No docker."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import someip_lint as sl  # noqa: E402
import studio_preflight as sp  # noqa: E402

ADDR = """1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever
3: wlo1    inet 192.168.1.67/24 brd 192.168.1.255 scope global dynamic noprefixroute wlo1\\       valid_lft 2048sec
2984: xverse-someip    inet 172.31.42.1/24 brd 172.31.42.255 scope global xverse-someip\\       valid_lft forever
"""
ROUTE_WIFI = "multicast 224.244.224.245 dev wlo1 src 192.168.1.67 uid 1000 \n    cache <mc>\n"
ROUTE_SOMEIP = "multicast 224.244.224.245 dev xverse-someip src 172.31.42.1 rt_offload_failed uid 1000 \n    cache <mc>\n"

BRIDGE_OK = """[info] Initializing vsomeip (3.6.1) application "gateway".
[info] Instantiating routing manager [Host].
[Router] Forwarding Zenoh vehicle/status/clock_status -> SOME/IP
[Router] Forwarding SOME/IP -> Zenoh adas/cruise_control/target_speed
"""
BRIDGE_D2 = """[info] Initializing vsomeip (3.6.1) application "gateway".
[info] Instantiating routing manager [Proxy].
[error] Couldn't connect to: /tmp/vsomeip-0 (Connection refused) / retrying...
[error] Couldn't connect to: /tmp/vsomeip-0 (Connection refused) / retrying...
"""
ECU_D4 = """2026-11-14 10:01:02.1 [info] OFFER(0101): [0bb8.0001:1.0] (true)
2026-11-14 10:01:05.3 [error] Requested major version:[0] in subscription to service: [0bb8.0001.0001] does not match with services major version:[1]
"""
ECU_OK = "2026-11-14 10:01:02.1 [info] OFFER(0101): [0bb8.0001:0.0] (true)\nREMOTE SUBSCRIBE(0000): [0bb8.0001.0001]\n"

MAPPING = {
    "zenoh_to_someip": [
        {"zenoh_key": "vehicle/status/clock_status", "service_id": 4660, "instance_id": 1, "event_group": 30500,
         "event_id": 30500},
    ],
    "someip_to_zenoh": [
        {"service_id": 3000, "instance_id": 1, "event_group": 1, "event_id": 30600,
         "zenoh_key": "adas/cruise_control/target_speed"},
        {"service_id": 3000, "instance_id": 1, "event_group": 1, "event_id": 30601,
         "zenoh_key": "adas/cruise_control/thruttle_req"},
    ],
}
GATEWAY = {"service_types": [
    {"service_id": 4660, "service_version_major": 0,
     "events": [{"event_name": "sim_clock_sts", "event_id": 30500, "eventgroup_ids": [30500]}],
     "remote_service_instances": [{"instance_specifier": "cc/input", "instance_id": 1}]},
    {"service_id": 3000, "service_version_major": 0,
     "events": [{"event_name": "adas_cc_target_speed_sts", "event_id": 30600, "eventgroup_ids": [1]},
                {"event_name": "adas_throttle_req", "event_id": 30601, "eventgroup_ids": [1]}],
     "local_service_instances": [{"instance_specifier": "cc/output", "instance_id": 1}]},
]}


def codes(res, level="ERROR"):
    return [c for lvl, c, _ in res if lvl == level]


class PreflightRoute(unittest.TestCase):
    def test_iface_with_unicast(self):
        self.assertEqual(sp.iface_with_addr(ADDR, "172.31.42.1"), "xverse-someip")
        self.assertIsNone(sp.iface_with_addr(ADDR, "10.0.0.1"))

    def test_route_via_wifi_fails_with_fix(self):            # D3, guide 12 S-1
        st, _, det = sp.sd_route_row(ROUTE_WIFI, "224.244.224.245", "xverse-someip")
        self.assertEqual(st, "FAIL")
        self.assertIn("dev wlo1", det)
        self.assertIn("sudo ip route add 224.244.224.245/32 dev xverse-someip", det)

    def test_route_via_someip_ok(self):
        self.assertEqual(sp.route_dev(ROUTE_SOMEIP), "xverse-someip")
        self.assertEqual(sp.sd_route_row(ROUTE_SOMEIP, "224.244.224.245", "xverse-someip")[0], "OK")

    def test_no_someip_interface_fails(self):
        self.assertEqual(sp.sd_route_row(ROUTE_WIFI, "224.244.224.245", None)[0], "FAIL")

    def test_sd_params_from_card_config_or_defaults(self):
        cfg = {"unicast": "172.31.42.1", "service-discovery": {"multicast": "224.0.0.1", "port": "30490"}}
        self.assertEqual(sp.sd_params(cfg), ("224.0.0.1", "172.31.42.1"))
        self.assertEqual(sp.sd_params(None), ("224.244.224.245", "172.31.42.1"))

    def test_image_folder_complete(self):                      # D1
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "qnx.ifs"
            img.write_text("x")
            st, _, det = sp.image_folder_row(str(img))
            self.assertEqual(st, "FAIL")
            for n in ("disk-qemu.vmdk", "disk-qemu", "id_ed25519"):
                self.assertIn(n, det)
                (Path(d) / n).write_text("x")
            self.assertEqual(sp.image_folder_row(str(img))[0], "OK")


class PreflightLiveLogs(unittest.TestCase):
    def test_pick_bridge(self):
        self.assertEqual(sp.pick_bridge("zenohd\nhpc-someip-bridge\nhpc-qnx-runner\n"), "hpc-someip-bridge")
        self.assertEqual(sp.pick_bridge("bridge-e2e\n"), "bridge-e2e")
        self.assertEqual(sp.pick_bridge(""), "bridge-e2e")

    def test_routing_host(self):                                # D2
        self.assertEqual(sp.routing_host_row(BRIDGE_OK)[0], "OK")
        self.assertEqual(sp.routing_host_row(BRIDGE_D2)[0], "FAIL")

    def test_reconnect_loop(self):                              # D2 / L-25
        st, _, det = sp.reconnect_row(BRIDGE_D2)
        self.assertEqual(st, "FAIL")
        self.assertIn("2 reconnects", det)
        self.assertEqual(sp.reconnect_row(BRIDGE_OK)[0], "OK")

    def test_ecu_major_mismatch_quoted(self):                   # D4, guide 12 S-3
        st, _, det = sp.ecu_mismatch_row(ECU_D4)
        self.assertEqual(st, "FAIL")
        self.assertIn("does not match with services major version:[1]", det)
        self.assertEqual(sp.ecu_mismatch_row(ECU_OK)[0], "OK")

    def test_forwarding(self):
        self.assertTrue(all(r[0] == "OK" for r in sp.forwarding_rows(BRIDGE_OK)))
        self.assertTrue(all(r[0] == "FAIL" for r in sp.forwarding_rows(BRIDGE_D2)))

    def test_live_uses_card_bridge_and_ecu_log(self):
        class P:
            def __init__(self, out, rc=0):
                self.stdout, self.stderr, self.returncode = out, "", rc

        def fake(cmd, **k):
            if cmd[:2] == ["docker", "ps"]:
                return P("hpc-someip-bridge\nhpc-qnx-runner\n")
            if cmd[:2] == ["docker", "inspect"]:
                return P("true\n")
            if cmd[:2] == ["docker", "exec"]:
                self.assertIn("root@172.31.42.20", cmd)
                return P(ECU_D4)
            self.assertIn("hpc-someip-bridge", cmd)
            return P(BRIDGE_OK)
        saved = sp.subprocess.run
        sp.subprocess.run = fake
        try:
            v = {w: s for s, w, _ in sp.live()}
        finally:
            sp.subprocess.run = saved
        self.assertEqual(v["live: hpc-someip-bridge is its own vsomeip routing host"], "OK")
        self.assertEqual(v["live: ECU accepts the bridge's subscriptions (no major mismatch)"], "FAIL")


class SomeipLint(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(codes(sl.lint(MAPPING, GATEWAY)), [])

    def test_major_1_for_3000_is_error(self):                  # D4
        gw = copy.deepcopy(GATEWAY)
        gw["service_types"][1]["service_version_major"] = 1
        res = sl.lint(MAPPING, gw)
        self.assertEqual(codes(res), ["E1"])
        self.assertIn("service 3000", [m for lvl, _, m in res if lvl == "ERROR"][0])

    def test_missing_event_id_is_error(self):
        gw = copy.deepcopy(GATEWAY)
        del gw["service_types"][1]["events"][1]                 # 30601 gone
        self.assertEqual(codes(sl.lint(MAPPING, gw)), ["E2"])

    def test_eventgroup_mismatch_is_error(self):
        gw = copy.deepcopy(GATEWAY)
        gw["service_types"][1]["events"][0]["eventgroup_ids"] = [30600]   # guide 12 S-6
        self.assertEqual(codes(sl.lint(MAPPING, gw)), ["E3"])

    def test_extra_offered_event_is_warning_and_unknown_service_info(self):
        m = copy.deepcopy(MAPPING)
        m["zenoh_to_someip"].append({"service_id": 4660, "instance_id": 1, "event_group": 30504, "event_id": 30504})
        m["someip_to_zenoh"].append({"service_id": 5000, "instance_id": 1, "event_group": 1, "event_id": 1})
        res = sl.lint(m, GATEWAY)
        self.assertEqual(codes(res), [])
        self.assertEqual(codes(res, "WARN"), ["W1"])
        self.assertEqual(codes(res, "INFO"), ["I1"])

    def test_consumed_event_never_offered_is_error(self):
        gw = copy.deepcopy(GATEWAY)
        gw["service_types"][0]["events"].append({"event_id": 30501, "eventgroup_ids": [30501]})
        self.assertEqual(codes(sl.lint(MAPPING, gw)), ["E5"])


if __name__ == "__main__":
    unittest.main()
