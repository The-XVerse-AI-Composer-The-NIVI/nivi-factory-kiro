"""P-006 System Integration Architect: generic core (map/hops, judges, desk, gate), adapters, stand-ins, wiring.
Acceptance cases replay REQ-002 boundary defects on synthetic captures: D4 (0x0BB8 offered with major 1 while the
bridge subscribes with 0 -> NACK), a wrong payload size, a Zenoh value out of range."""
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

S = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(S))
import capabilities  # noqa: E402
import sia  # noqa: E402
import sia_adapters as ad  # noqa: E402
import sia_stub as st  # noqa: E402
import someip_sniff as sn  # noqa: E402

CAT = {
    "carla-sim": {"processes": ["CarlaUE4"], "sia": {"adapter": "host-process", "transports": ["zenoh"]}},
    "xcom-gateway": {"containers": ["bridge-e2e"], "sia": {"adapter": "container", "router": True,
                                                           "transports": ["zenoh", "someip"]}},
    "ecu-a": {"containers": ["ecu-a-1"], "sia": {"adapter": "qnx-runner", "transports": ["someip"]}},
    "vcu": {"processes": ["vcu"], "sia": {"adapter": "host-process", "transports": ["zenoh"]}},
}


def fake_req(tmp_path, cat=CAT):
    rq = object.__new__(sia.Req)
    rq.req, rq.feature, rq.ws, rq.root = "REQ-X", "feat", tmp_path, tmp_path / "root"
    rq.dir = tmp_path / "03-system-architecture" / "sia"
    (rq.dir / "evidence").mkdir(parents=True)
    rq.cfg, rq.cat, rq.router_ecus = {}, cat, ("xcom-gateway",)
    rq.ctx = {"root": str(rq.root), "feature": "feat", "timeout": 5}
    return rq


SIGS = {
    "SIG-1": {"id": "SIG-1", "name": "speed", "producer": "carla-sim", "consumers": ["ecu-a", "vcu"],
              "zenoh": "vehicle/speed", "someip": {"service": "0x1234", "instance": "1", "eventgroup": "30501",
                                                   "event": "30501"}, "type": "float32", "range": [0, 260]},
    "SIG-2": {"id": "SIG-2", "name": "throttle", "producer": "ecu-a", "consumers": ["vcu"], "zenoh": "adas/throttle",
              "someip": {"service": "0x0BB8", "instance": "1", "eventgroup": "1", "event": "30601"}, "type": "float32",
              "range": [-3, 2]},
}


# ── stand-ins speak the wire format the sniffer parses ──

def test_stub_packets_roundtrip_through_the_sniffer():
    m = list(sn.someip_msgs(st.offer_packet(0x0BB8, 1, 0, "172.31.42.20", 30602), 0))[0]
    assert m["kind"] == "sd" and m["entries"][0] == {"service": "0x0bb8", "instance": "0x0001", "major": 0, "ttl": 3,
                                                     "minor": 0, "type": "OFFER"}
    e = list(sn.someip_msgs(st.event_packet(0x0BB8, 0x8001, "float32", 42.5), 8))[0]
    assert e["kind"] == "event" and e["len"] == 4 and e["payload"] == "422a0000"
    nack = list(sn.someip_msgs(st.sd_message(st.ack_entry(0x0BB8, 1, 0, 1, ttl=0)), 0))[0]["entries"][0]
    assert nack["type"] == "SUBSCRIBE_NACK"


def test_stub_parses_a_subscribe_and_its_endpoint():
    import struct
    sub = struct.pack("!BBBB", 0x06, 0, 0, 0x10) + struct.pack("!HH", 0x0BB8, 1) + bytes([1]) + (3).to_bytes(3, "big") \
        + struct.pack("!BBH", 0, 0, 1)
    ents, ep = st.parse_subscribes(st.sd_message(sub, st.ipv4_option("172.31.42.1", 30509)))
    assert ents == [{"service": 0x0BB8, "instance": 1, "major": 1, "ttl": 3, "counter": 0, "eventgroup": 1}]
    assert ep == ("172.31.42.1", 30509)


# ── generic routing: hops come from transports in the catalogue, not from stack names ──

def test_hops_route_someip_ends_through_the_router(tmp_path):
    rq = fake_req(tmp_path)
    hs = {h["id"]: h for h in sia.hops(rq, SIGS)}
    # zenoh producer -> someip consumer: zenoh to the router, then SOME/IP router -> ECU
    assert (hs["H-SIG-1-ecu-a-1"]["transport"], hs["H-SIG-1-ecu-a-1"]["to"]) == ("zenoh", "xcom-gateway")
    assert (hs["H-SIG-1-ecu-a-2"]["transport"], hs["H-SIG-1-ecu-a-2"]["from"]) == ("someip", "xcom-gateway")
    # zenoh -> zenoh: one hop, no bridge
    assert [h["transport"] for k, h in hs.items() if k.startswith("H-SIG-1-vcu")] == ["zenoh"]
    # someip producer -> zenoh consumer: SOME/IP to the router, then zenoh
    assert [hs[f"H-SIG-2-vcu-{n}"]["transport"] for n in (1, 2)] == ["someip", "zenoh"]
    assert hs["H-SIG-2-vcu-1"]["fields"]["offerer"] == "ecu-a"


def test_parse_helpers():
    assert sia.parse_someip("service 0x1234, instance 1, eventgroup 30501, event 30501") == {
        "service": "0x1234", "instance": "1", "eventgroup": "30501", "event": "30501"}
    assert sia.parse_someip("—") is None
    assert sia.parse_range("0 … 260 / 0.01") == [0.0, 260.0]
    assert sia.norm_type("float32 / km/h") == "float32"
    assert sia.ecus_of("`hpc`, `vcu`, `hpc`") == ["hpc", "vcu"]


# ── judges: REQ-002 defects become contradicted fields ──

def hop2():
    return {"id": "H", "transport": "someip", "fields": {"service": "0x0BB8", "instance": "1", "major": "0",
                                                         "eventgroup": "1", "event": "30601", "type": "float32"}}


def sd(entries, src="172.31.42.20:30490"):
    return {"kind": "sd", "src": src, "dst": "224.244.224.245:30490", "entries": entries}


def test_d4_major_mismatch_and_nack_are_contradicted():
    msgs = [sd([{"type": "OFFER", "service": "0x0bb8", "instance": "0x0001", "major": 1, "ttl": 3}]),
            sd([{"type": "SUBSCRIBE_NACK", "service": "0x0bb8", "instance": "0x0001", "major": 0, "ttl": 0,
                 "eventgroup": "0x0001"}], src="172.31.42.1:30490")]
    r = sia.judge_someip(hop2(), msgs, "ev")
    assert r["offer"]["status"] == "measured"
    assert r["major"]["status"] == "contradicted" and r["major"]["observed"] == [1]
    assert r["subscription"]["status"] == "contradicted"


def test_good_hop_is_measured_and_wrong_payload_size_is_contradicted():
    good = [sd([{"type": "OFFER", "service": "0x0bb8", "instance": "0x0001", "major": 0, "ttl": 3},
                {"type": "SUBSCRIBE_ACK", "service": "0x0bb8", "instance": "0x0001", "major": 0, "ttl": 3,
                 "eventgroup": "0x0001"}]),
            {"kind": "event", "service": "0x0bb8", "method": "0x7789", "len": 4}]
    r = sia.judge_someip(hop2(), good, "ev")
    assert {k: v["status"] for k, v in r.items()} == {"offer": "measured", "major": "measured", "instance": "measured",
                                                       "subscription": "measured", "event": "measured"}
    bad = good[:1] + [{"kind": "event", "service": "0x0bb8", "method": "0x7789", "len": 8}]
    assert sia.judge_someip(hop2(), bad, "ev")["event"]["status"] == "contradicted"


def test_no_capture_is_assumed_never_measured():
    r = sia.judge_someip(hop2(), [], "no capture")
    assert r["offer"]["status"] == "assumed"


def test_zenoh_judge_range_and_silence():
    h = {"fields": {"key": "k", "type": "float32", "range": [0, 260]}}
    assert sia.judge_zenoh(h, {"k": {"n": 20, "rate_hz": 20.0, "values": ["10.5", "11"]}}, "e")["range"]["status"] == "measured"
    assert sia.judge_zenoh(h, {"k": {"n": 3, "rate_hz": 1.0, "values": ["300"]}}, "e")["range"]["status"] == "contradicted"
    assert sia.judge_zenoh(h, {"k": {"n": 0, "rate_hz": 0, "values": []}}, "e")["key"]["status"] == "contradicted"
    assert sia.judge_zenoh(h, {}, "e")["key"]["status"] == "assumed"


# ── boundary desk ──

def test_desk_ask_answer_fact_lesson_and_contract_change(tmp_path, monkeypatch):
    rq = fake_req(tmp_path)
    monkeypatch.setattr(sia, "Req", lambda req: rq)
    sia.cmd_ask(SimpleNamespace(req="REQ-X", pkg="ecu-a/TEAM-COM", text="Which major does the bridge subscribe 0x0BB8 with?",
                                by="builder"))
    qs = sia.questions(rq)
    assert [(q["pkg"], q["n"], q["status"]) for q in qs] == [("ecu-a/TEAM-COM", 1, "open")]
    sia.cmd_answer(SimpleNamespace(req="REQ-X", pkg="ecu-a/TEAM-COM", n=1, answer="major 0 (sniffed SubscribeEventgroup)",
                                   evidence="sia/evidence/x.jsonl", fact="bridge subscribes 0x0BB8 with major 0",
                                   lesson="the bridge always subscribes with major 0", contract_change="0x0BB8 major 0"))
    assert sia.questions(rq)[0]["status"] == "answered"
    assert "major 0" in (tmp_path / "10-teams" / "shared" / "facts.md").read_text()
    assert (tmp_path / "90-harvest" / "sia-lessons.md").exists()
    assert list((tmp_path / "changes").glob("CR-draft-sia-*.md"))


# ── gate ──

def test_check_gate(tmp_path, monkeypatch, capsys):
    rq = fake_req(tmp_path)
    monkeypatch.setattr(sia, "Req", lambda req: rq)
    assert sia.cmd_check(SimpleNamespace(req="REQ-X")) == 1          # no spike: NOT PROBED
    vc = {"where": "live", "at": "t", "hops": {"H1": {"fields": {"key": {"status": "measured"}}}}, "experiments": {}}
    rq.p("verified-contract.yaml").write_text(yaml.safe_dump(vc))
    assert sia.cmd_check(SimpleNamespace(req="REQ-X")) == 0
    vc["hops"]["H2"] = {"fields": {"major": {"status": "contradicted"}}}
    rq.p("verified-contract.yaml").write_text(yaml.safe_dump(vc))
    assert sia.cmd_check(SimpleNamespace(req="REQ-X")) == 1
    assert "1 of 2 hops fully measured" in capsys.readouterr().out


# ── adapters ──

def test_adapter_kinds_and_live_guard():
    assert ad.kind_of({"containers": ["x"]}) == "container"
    assert ad.kind_of({"processes": ["p"]}) == "host-process"
    assert ad.kind_of({}) == "stub-only"
    assert isinstance(ad.for_ecu("n", {"sia": {"adapter": "does-not-exist"}}), ad.StubOnly)
    a = ad.for_ecu("x", {"containers": ["x-1"]})
    for cmd in ("slay someipd", "docker stop x", "echo 1 > /tmp/f", "kill -9 1"):
        with pytest.raises(PermissionError):
            a.exec(cmd)
    with pytest.raises(NotImplementedError):
        ad.for_ecu("v", {"processes": ["v"]}).bench_up(None)


def test_every_catalogue_ecu_has_a_known_adapter():
    import nivi_paths
    for ecu, e in ad.catalogue(nivi_paths.config()).items():
        assert ad.kind_of(e) in ad.REGISTRY, ecu


# ── wiring ──

def test_capabilities_route_boundary_and_integration_to_the_sia():
    assert capabilities.who_can_fix("boundary") == "system-integration-architect"
    assert capabilities.who_can_fix("integration") == "system-integration-architect"
    assert capabilities.who_can_fix("code") == "builder"


def test_team_session_blocked_on_boundary_is_answered_and_rerun(monkeypatch):
    import phaseb
    calls = []

    class R:
        def llm(self, role, tier, tc, prompt, cwd, **kw):
            calls.append(prompt)
            return {"status": "done", "summary": "ok"}
    r = R()
    monkeypatch.setattr(phaseb, "sia_desk", lambda r_, role, pkg, q: (True, "/q.md", "x\n## Answer\nmajor 0"))
    res = phaseb.Run.boundary_desk(r, "builder", "opus", "implementation", "TASK", "/c",
                                   {"status": "blocked", "reason": "boundary", "boundary_question": "major?"},
                                   {"package": "ecu-a/TEAM"})
    assert res["status"] == "done" and "BOUNDARY ANSWER 1" in calls[0] and "major 0" in calls[0]
    monkeypatch.setattr(phaseb, "sia_desk", lambda r_, role, pkg, q: (False, "/q.md", ""))
    res = phaseb.Run.boundary_desk(r, "builder", "opus", "implementation", "TASK", "/c",
                                   {"status": "blocked", "reason": "boundary", "summary": "s"}, {"package": "p"})
    assert res["reason"] == "other" and "not settled" in res["summary"]
    # a reviewer / analyst session is never routed to the desk
    res = phaseb.Run.boundary_desk(r, "code-reviewer", "opus", "x", "T", "/c", {"status": "blocked", "reason": "boundary"}, {})
    assert res["reason"] == "other"


def test_sia_cli_help_runs():
    p = subprocess.run([sys.executable, str(S / "sia.py"), "--help"], capture_output=True, text=True)
    assert p.returncode == 0 and "boundary" in p.stdout


def test_nothing_measured_is_not_a_pass(tmp_path, monkeypatch):
    rq = fake_req(tmp_path)
    monkeypatch.setattr(sia, "Req", lambda req: rq)
    vc = {"where": "live", "at": "t", "hops": {"H1": {"fields": {"key": {"status": "assumed"}}}}, "experiments": {}}
    rq.p("verified-contract.yaml").write_text(yaml.safe_dump(vc))
    assert sia.cmd_check(SimpleNamespace(req="REQ-X")) == 1
    rq.p("acceptance.yaml").write_text(yaml.safe_dump({"checks": []}))
    assert sia.cmd_accept(SimpleNamespace(req="REQ-X", where="live", seconds=1)) == 1


# ── bench companions, release boot, open-loop replay (SYS-T-02 class: replay a golden trace into a bench ECU) ────

def fake_bench(tmp_path, **meta):
    b = SimpleNamespace(name="xvt-feat-sia", network="xvt-feat-sia", out=tmp_path, image_override={}, releases={},
                        images=[], meta={"router_net": "tcp/xvt-feat-sia-router:7447", **meta})
    return b


def test_companion_argv_from_catalogue_with_netns_holder(tmp_path):
    spec = {"name": "bridge", "image": "br:latest", "pre_net": "ip addr add 10.0.0.1/24 dev eth0",
            "mounts": ["{root}/cfg:/c:ro"], "env": {"ZENOH_CONNECT": "{router}"}, "workdir": "/w",
            "command": ["bash", "-c", "./gw"]}
    ap = ad.for_ecu("ecu-a", {"sia": {"adapter": "container", "companions": [spec]}}, {"root": "/r"})
    b = fake_bench(tmp_path)
    name, img, argv, holder = ap.companion_argv(b, spec)
    assert name == "xvt-feat-sia-ecu-a-bridge" and img == "br:latest"
    assert argv[argv.index("--network") + 1] == f"container:{name}-net"
    assert "ZENOH_CONNECT=tcp/xvt-feat-sia-router:7447" in argv and "/r/cfg:/c:ro" in argv
    assert argv[-4:] == ["br:latest", "bash", "-c", "./gw"]
    assert holder[holder.index("--network") + 1] == b.network and "NET_ADMIN" in holder
    assert holder[-1].startswith("ip addr add 10.0.0.1/24") and f"nivi.sia={b.name}" in argv
    b.image_override["ecu-a.bridge"] = "br:pinned"                  # --image ECU.companion=IMG
    assert ap.companion_argv(b, spec)[1] == "br:pinned"


def test_release_boot_never_adds_a_foreign_image_to_the_removal_list(tmp_path, monkeypatch):
    rel = tmp_path / "rel"
    rel.mkdir()
    (rel / "qnx.ifs").write_bytes(b"x")
    calls = []
    monkeypatch.setattr(ad, "sh", lambda cmd, **k: (calls.append(cmd), (0, "healthy"))[1])
    monkeypatch.setattr(ad, "running_containers", lambda: {"xvt-feat-sia-ecu-a"})
    ap = ad.for_ecu("ecu-a", {"sia": {"adapter": "qnx-runner", "release_image": "runner:enrolled", "cpus": 3}}, {})
    b = fake_bench(tmp_path)
    b.releases["ecu-a"] = rel
    got = ap.bench_up(b)
    run = next(c for c in calls if c[:2] == ["docker", "run"])
    assert got["released"] and run[-1] == "runner:enrolled" and f"{rel}:/qnx:ro" in run and "--cpus" in run
    assert b.images == []                                            # down never removes the enrolled image
    ap2 = ad.for_ecu("ecu-a", {"sia": {"adapter": "qnx-runner"}}, {})
    with pytest.raises(RuntimeError, match="needs the runner image"):
        ap2.bench_up(b)


def test_replay_inputs_are_off_bench_producers_feeding_bench_ecus():
    m = {"signals": {"S1": {"zenoh": "in/a", "producer": "carla-sim", "consumers": ["ecu-a"]},
                     "S2": {"zenoh": "out/b", "producer": "ecu-a", "consumers": ["vcu"]},
                     "S3": {"zenoh": "in/c", "producer": "carla-sim", "consumers": ["vcu"]},
                     "S4": {"zenoh": "in/d", "producer": "vcu", "consumers": ["ecu-a"]}}}
    assert sia.replay_inputs(m, ["ecu-a", "xcom-gateway"], {"in/a", "out/b", "in/c", "in/d"}) == ["in/a", "in/d"]


def test_window_marks_and_back_to_back_judge():
    pub = [(1.0, "e", "0"), (2.0, "e", "1"), (3.0, "x", "5"), (4.0, "e", "0.0")]
    assert sia.window_marks(pub, "W@e>=0.5") == [(2.0, "W"), (4.0, "W-off")]
    ref = [(1.0, "1.00"), (1.1, "2.0"), (1.2, "3.0")]
    rec = [(0.98, "1.01"), (1.13, "2.04"), (1.30, "3.0")]               # last one 100 ms late
    r = sia.back_to_back(ref, rec, 0.05, 0.05)
    assert (r["n"], r["matched"], r["verdict"]) == (3, 2, "FAIL") and r["worst"][0][0] == 1.2
    assert sia.back_to_back(ref, rec, 0.05, 0.12)["verdict"] == "PASS"
    assert sia.back_to_back([], rec, 0.05, 0.05)["verdict"] == "NOT RUN"


def test_read_trace_gz_and_plain(tmp_path):
    import gzip
    rows = [{"t": 2, "k": "a", "v": "1"}, {"t": 1, "k": "b", "v": "2"}]
    with gzip.open(tmp_path / "zenoh.jsonl.gz", "wt") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))
    assert [r["t"] for r in sia.read_trace(tmp_path)] == [1, 2]


def test_step_per_event_once_vs_reapplied():
    ev = [(10.0, "5.0"), (20.0, "-5.0")]
    once = [(9.9, "43"), (10.05, "48"), (15.0, "48"), (20.05, "43"), (25.0, "43")]
    r = sia.step_per_event(ev, once, 0.05)
    assert r["verdict"] == "PASS" and [e["after"] for e in r["events"]] == [48.0, 43.0]
    again = [(9.9, "43"), (10.05, "58"), (10.1, "68"), (20.05, "63"), (20.1, "53")]   # score-adas re-applies (OP-31)
    assert sia.step_per_event(ev, again, 0.05)["verdict"] == "FAIL"
    assert sia.step_per_event([], once, 0.05)["verdict"] == "NOT RUN"
    assert sia.fnum("true") == 1.0 and sia.window_marks([(1, "e", "true"), (2, "e", "false")], "W@e>=0.5") == \
        [(1, "W"), (2, "W-off")]


def test_delta_rule_baseline_misses_are_no_defect_own_checks_are():
    cand = [{"b2b t": 1, "once d": 0, "C-1": 0}, {"b2b t": 3, "once d": 0, "C-1": 0}]
    base = [{"b2b t": 3, "once d": 1, "C-1": 0}, {"b2b t": 1, "once d": 1, "C-1": 0}]
    rows, v = sia.delta_verdict(cand, base, own=["once"])
    assert v == "PASS" and rows["b2b t"]["verdict"] == "PASS (= baseline)" and rows["once d"]["verdict"] == "PASS"
    rows, v = sia.delta_verdict([{"b2b t": 4}], base)
    assert v == "FAIL" and rows["b2b t"]["verdict"].startswith("FAIL (worse")
    assert sia.delta_verdict([{"once d": 1}], base, own=["once"])[1] == "FAIL"   # own: the baseline does not excuse
    assert sia.replay_checks({"b2b": {"k": {"n": 5, "matched": 4}}, "criteria": {"C@S": "NO DATA"}}) == \
        {"b2b k": 1, "C@S": 1}
