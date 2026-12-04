#!/usr/bin/env python3
"""NIVI System Integration Architect (SIA, P-006): the one tool of the factory's linking role between the teams.

The SIA owns SYS.3 evidence and SYS.4 integration: it knows every ECU of X-Verse (the ECU catalogue), wires the ones a
request touches together, runs experiments on the interfaces between them and turns the results into facts the teams
build against. This tool is generic: the UC (§3 ECUs, §4 signals, §10 routes), the interface contract when there is
one, and the catalogue say WHAT to integrate; the adapters (sia_adapters.py, one per ECU kind) say HOW to reach an ECU.
No stack, feature or ECU name is coded here.

  map     REQ                         the integration map: ECUs (status, stack, adapter, live state), and every hop of
                                      every signal route (zenoh / bridge / SOME/IP) with the fields to prove
  bench   REQ up|down|status [--ecu E ...] [--po-go WHO] [--app ECU=DIR]
                                      an isolated bench (xvt-<feature>-sia: own network, image tags, out dir); copies of
                                      existing ECUs only with the PO's go (constitution 3c), recorded; `down` removes all
  stub    REQ --ecu E [--seconds 60] [--where bench]
                                      contract stand-in for ECU E (its SOME/IP offers and Zenoh outputs, from the UC/contract)
  probe   REQ [--where live|bench] [--seconds 12] [--only H-..]
                                      measure every hop: Zenoh key seen + rate + value in range; SOME/IP offer (major,
                                      instance), subscription ACK/NACK, event on the wire (payload size); plus the
                                      experiments in sia/experiments.yaml. Live = the PO's X-Verse, read-only.
                                      Writes sia/verified-contract.yaml (each field measured | contradicted | assumed)
  exp     REQ --ecu E --cmd "<cmd>" --question "<q>" [--expect RE] [--where live|bench] [--id X-n] [--save]
                                      one experiment on one ECU (inside it, via its adapter); --save adds it to the plan
  accept  REQ [--where live|bench]    the integration acceptance test: re-run the frozen probes per pair of ECUs
                                      (sia/acceptance.yaml), PASS/FAIL per pair; exit 1 on FAIL
  ask     REQ --pkg ECU/TEAM --text "<question>"        a team's boundary question -> 10-teams/<pkg>/boundary-q-<n>.md
  desk    REQ                         open boundary questions
  answer  REQ --pkg P --n N --answer "<a>" --evidence PATH [--fact "<f>"] [--lesson "<l>"] [--contract-change "<c>"]
                                      close a question: the fact goes to the shared facts file at once, a lesson to the
                                      harvest, a contract change to a CR draft for the conductor (never a private deal)
  check   REQ                         gate for A7 / H1: "interfaces proven: n of m hop fields (k assumed, c contradicted)";
                                      exit 1 when no probe ran or a field is contradicted
  report  REQ                         (re)write sia/spike-report.md from the map, the verified contract and the desk
  replay  REQ --trace DIR --scenario S [--inputs K..] [--mark ID@KEY>=V] [--b2b K..] [--b2b-until K]
          [--step-per-event IN=OUT]   open-loop replay of a recorded trace into the bench ECUs (inputs with their
                                      original timing on the bench router), outputs recorded and judged: §13 criteria
                                      (criteria.py), back-to-back with the trace, once-per-event -> sia/bench/replay-*/
  delta   REQ --runs D.. --baseline D.. [--own C..]
                                      baseline-delta verdict over N replays of the candidate vs N of the untouched
                                      baseline on the same bench (a miss the baseline also has is no defect)
  selftest                            the SIA's own check on real sockets (REQ-002 D4 replay with stand-ins, ~40 s)

Everything goes to <spec ws>/03-system-architecture/sia/ (map.json, integration-map.md, verified-contract.yaml,
acceptance.yaml, experiments.yaml, bench.json, evidence/). Output on stdout is short (agents read files, not dumps).
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nivi_paths  # noqa: E402
import sia_adapters as ad  # noqa: E402

HOME = nivi_paths.HOME
SCRIPTS = HOME / "scripts"
SNIFF_IMAGE = "python:3.12-alpine"
ROUTER_ECUS_DEFAULT = ("xcom-gateway",)
SIZES = {"float32": 4, "float64": 8, "uint8": 1, "uint16": 2, "uint32": 4, "int32": 4, "bool": 1, "boolean": 1}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ── request, workspace, catalogue ─────────────────────────────────────────────────────────────────────────────────

class Req:
    def __init__(self, req):
        st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
        self.req, self.feature, self.ws = req, st["feature"], Path(st["workspace"])
        self.root = nivi_paths.TRYOUT / self.feature
        self.dir = self.ws / "03-system-architecture" / "sia"
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "evidence").mkdir(exist_ok=True)
        self.cfg = nivi_paths.config()
        self.cat = ad.catalogue(self.cfg)
        sia_cfg = self.cfg.get("sia") or {}
        self.router_ecus = tuple(sia_cfg.get("router_ecus") or [e for e, v in self.cat.items()
                                                                 if ((v or {}).get("sia") or {}).get("router")]
                                 or ROUTER_ECUS_DEFAULT)
        mach = nivi_paths.merged("machine")
        self.ctx = {"root": str(self.root), "feature": self.feature, "autoverse": str(nivi_paths.AUTOVERSE), "timeout": int(sia_cfg.get("exec_timeout_s", 60)),
                    "qnx_sdp": os.path.expanduser(str(mach.get("qnx_sdp", ""))),
                    "qnx_license": os.path.expanduser(str(mach.get("qnx_license", "")))}

    def uc_file(self):
        fs = sorted(self.ws.glob("UC-*.md"))
        return fs[0] if fs else None

    def contract(self):
        f = self.ws / "10-teams" / "interface-contract.yaml"
        return (yaml.safe_load(f.read_text()) or {}) if f.exists() else {}

    def adapter(self, ecu):
        return ad.for_ecu(ecu, self.cat.get(ecu), self.ctx)

    def p(self, name):
        return self.dir / name


def strip(s):
    return str(s or "").replace("`", "").strip()


def ecus_of(cell):
    return list(dict.fromkeys(x for x in re.findall(r"[a-z0-9][a-z0-9-]*", strip(cell).split("(")[0]) if x))


def parse_someip(cell):
    c = strip(cell)
    if not c or c in ("—", "-", "none", "None"):
        return None
    out = {}
    for k in ("service", "instance", "eventgroup", "event", "major", "port"):
        m = re.search(rf"{k}\s*[:=]?\s*(0x[0-9a-fA-F]+|\d+)", c)
        if m:
            out[k] = m.group(1)
    return out if out.get("service") else None


def norm_type(t):
    t = strip(t).lower()
    for k in ("float64", "float32", "uint32", "uint16", "uint8", "int32", "bool"):
        if k in t:
            return k
    return "boolean" if "boolean" in t else t.split("/")[0].strip()[:20]


def parse_range(cell):
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:…|\.\.|to)\s*(-?\d+(?:\.\d+)?)", strip(cell))
    return [float(m.group(1)), float(m.group(2))] if m else None


def signals(rq):
    """Signals from the UC §4 SIG blocks, refined by the interface contract (B2a) when it exists."""
    out = {}
    uf = rq.uc_file()
    if uf:
        import uc_tools
        d = uc_tools.parse(uf)
        for b in d["blocks"]:
            if b["kind"] != "SIG":
                continue
            a = b["attrs"]
            out[b["id"]] = {"id": b["id"], "name": strip(b["title"]), "producer": (ecus_of(a.get("Producer")) or ["?"])[0],
                            "consumers": ecus_of(a.get("Consumers")), "zenoh": strip(a.get("Zenoh key")) or None,
                            "someip": parse_someip(a.get("SOME/IP")), "can": strip(a.get("CAN")) or None,
                            "type": norm_type(a.get("Type / unit")), "range": parse_range(a.get("Range / resolution")),
                            "cycle": strip(a.get("Cycle / event")), "source": "UC §4"}
    for s in rq.contract().get("signals") or []:
        cur = out.setdefault(s["id"], {"id": s["id"], "source": "contract"})
        cur.update({k: v for k, v in {
            "name": s.get("name"), "producer": str(s.get("producer", "")).split("/")[0] or cur.get("producer"),
            "consumers": list(dict.fromkeys(str(c).split("/")[0] for c in s.get("consumers") or [])) or cur.get("consumers"),
            "zenoh": s.get("zenoh"), "someip": {k: str(v) for k, v in (s.get("someip") or {}).items()} or cur.get("someip"),
            "type": norm_type(s.get("type")) if s.get("type") else cur.get("type"),
            "range": parse_range(s.get("range")) or cur.get("range"), "cycle": s.get("cycle") or cur.get("cycle")}.items()
            if v})
        cur["source"] = "UC §4 + contract" if cur.get("source") == "UC §4" else "contract"
    return out


def transports(rq, ecu):
    e = rq.cat.get(ecu) or {}
    t = (e.get("sia") or {}).get("transports")
    return set(t) if t else {"zenoh"}


def hops(rq, sigs):
    """Every hop of every route, generic: a SOME/IP end goes through the router ECU (bridge) between Zenoh and
    SOME/IP; two Zenoh ends meet on the router. One hop per (signal, consumer, segment)."""
    out = []
    via = rq.router_ecus[0] if rq.router_ecus else "router"
    for sid, s in sigs.items():
        for c in [c for c in s.get("consumers") or [] if c != s.get("producer")]:
            p = s.get("producer")
            seg = []
            p_si, c_si = "someip" in transports(rq, p) and s.get("someip"), "someip" in transports(rq, c) and s.get("someip")
            if p_si:
                seg.append(("someip", p, via))
            if s.get("zenoh"):
                seg.append(("zenoh", p if not p_si else via, c if not c_si else via))
            if c_si:
                seg.append(("someip", via, c))
            if not seg and s.get("can"):
                seg.append(("can", p, c))
            for n, (tr, a, b) in enumerate(seg, 1):
                h = {"id": f"H-{sid}-{c}-{n}", "signal": sid, "name": s.get("name"), "transport": tr, "from": a, "to": b,
                     "pair": f"{s.get('producer')}->{c}"}
                if tr == "zenoh":
                    h["fields"] = {"key": s.get("zenoh"), "type": s.get("type"), "range": s.get("range"),
                                   "cycle": s.get("cycle")}
                elif tr == "someip":
                    si = s.get("someip") or {}
                    h["fields"] = {"service": si.get("service"), "instance": si.get("instance"),
                                   "major": si.get("major", "0"), "eventgroup": si.get("eventgroup"),
                                   "event": si.get("event"), "type": s.get("type"),
                                   "offerer": a if tr == "someip" and a != via else via,
                                   "subscriber": b if b != via else via}
                else:
                    h["fields"] = {"can_id": s.get("can")}
                out.append(h)
    return out


def ecus(rq, sigs):
    out = {}
    uf = rq.uc_file()
    rows = []
    if uf:
        import uc_tools
        rows = uc_tools.parse(uf).get("ecus_section3") or []
    status = {r["ecu"]: strip(r["row"][2]) for r in rows if len(r.get("row", [])) > 2}
    names = set(status) | {s.get("producer") for s in sigs.values()} | {c for s in sigs.values() for c in s.get("consumers") or []}
    for e in sorted(n for n in names if n and n != "?"):
        a = rq.adapter(e)
        out[e] = {**a.describe(), "status": status.get(e, "involved"), "in_catalogue": e in rq.cat,
                  "transports": sorted(transports(rq, e))}
    return out


# ── map ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def cmd_map(a):
    rq = Req(a.req)
    sigs = signals(rq)
    es = ecus(rq, sigs)
    for e, d in es.items():
        try:
            d["live"] = rq.adapter(e).state()
        except Exception as x:  # noqa: BLE001
            d["live"] = {"running": False, "where": "-", "detail": f"state error: {x}"}
    hs = hops(rq, sigs)
    m = {"req": rq.req, "feature": rq.feature, "at": now(), "ecus": es, "signals": sigs, "hops": hs}
    rq.p("map.json").write_text(json.dumps(m, indent=1, default=str))
    md = [f"# Integration map {rq.req} ({rq.feature}) — generated {m['at']} by sia.py (no LLM)", "",
          "## ECUs", "", "| ECU | UC status | stack | adapter | bench copy | transports | live now |", "|---|---|---|---|---|---|---|"]
    for e, d in es.items():
        md.append(f"| {e} | {d['status']} | {d.get('stack', '')[:40]} | {d['adapter']} | {'yes' if d['can_bench'] else 'stand-in'} | "
                  f"{', '.join(d['transports'])} | {d['live']['detail'][:30]} |")
    md += ["", "## Hops (what the SIA proves)", "", "| Hop | Signal | transport | from → to | fields |", "|---|---|---|---|---|"]
    for h in hs:
        f = ", ".join(f"{k}={v}" for k, v in h["fields"].items() if v not in (None, "", []))
        md.append(f"| {h['id']} | {h['signal']} {h.get('name') or ''} | {h['transport']} | {h['from']} → {h['to']} | {f[:110]} |")
    missing = [e for e, d in es.items() if not d["in_catalogue"]]
    if missing:
        md += ["", f"**Not in the ECU catalogue (stand-in only until classified):** {', '.join(missing)}"]
    rq.p("integration-map.md").write_text("\n".join(md) + "\n")
    print(f"map {rq.req}: {len(es)} ECUs, {len(sigs)} signals, {len(hs)} hops -> {rq.p('integration-map.md')}")
    print("  live: " + ", ".join(f"{e}={'up' if d['live']['running'] else 'down'}" for e, d in es.items()))
    if missing:
        print(f"  not in the catalogue: {', '.join(missing)}")
    return m


def load_map(rq):
    f = rq.p("map.json")
    if not f.exists():
        ns = argparse.Namespace(req=rq.req)
        return cmd_map(ns)
    return json.loads(f.read_text())


# ── bench ─────────────────────────────────────────────────────────────────────────────────────────────────────────

class Bench:
    def __init__(self, rq):
        self.rq, self.feature = rq, rq.feature
        self.name = f"xvt-{rq.feature}-sia"
        self.network = self.name
        self.out = rq.dir / "bench"
        self.out.mkdir(exist_ok=True)
        self.meta_f = rq.p("bench.json")
        self.meta = json.loads(self.meta_f.read_text()) if self.meta_f.exists() else {}
        self.images = self.meta.get("images", [])
        self.twin_services = set(self.meta.get("twin_services", []))
        self.apps, self.releases, self.image_override = {}, {}, {}

    def ensure_router(self):
        """The bench's own Zenoh router (never the PO's): in-network `router_net` for companions, `router_host` on
        127.0.0.1 for the factory's publishers and recorders."""
        if self.meta.get("router_host") and f"{self.name}-router" in ad.running_containers():
            return self.meta["router_host"]
        c = self.rq.cfg.get("sia") or {}
        port = int(c.get("bench_router_port", 17448))
        rc, out = ad.sh(["docker", "run", "-d", "--name", f"{self.name}-router", "--network", self.network,
                         "--label", f"nivi.sia={self.name}", "-p", f"127.0.0.1:{port}:7447",
                         c.get("router_image", "eclipse/zenoh:1.3.4")])
        if rc:
            raise RuntimeError(f"bench router: {out[-300:]}")
        time.sleep(2)
        self.meta.update({"router_net": f"tcp/{self.name}-router:7447", "router_host": f"tcp/127.0.0.1:{port}"})
        return self.meta["router_host"]

    def save(self):
        self.meta.update({"name": self.name, "network": self.network, "images": self.images,
                          "twin_services": sorted(self.twin_services)})
        self.meta_f.write_text(json.dumps(self.meta, indent=1))


def pi_reachable():
    import socket
    try:
        with socket.create_connection(("172.31.42.22", 22), timeout=2):
            return True
    except OSError:
        return False


def cmd_bench(a):
    rq = Req(a.req)
    b = Bench(rq)
    if a.action == "status":
        rc, out = ad.sh(["docker", "ps", "-a", "--filter", f"label=nivi.sia={b.name}", "--format", "{{.Names}} {{.Status}}"])
        print(f"bench {b.name}: network {b.network} · {b.meta.get('po_go', 'no PO go recorded')}")
        print(out.strip() or "  (no containers)")
        for e, d in (b.meta.get("ecus") or {}).items():
            print(f"  {e}: {d}")
        return 0
    if a.action == "down":
        for e in (b.meta.get("ecus") or {}):
            try:
                rq.adapter(e).bench_down(b)
            except Exception as x:  # noqa: BLE001
                print(f"  {e}: down: {x}")
        for c in ad.sh(["docker", "ps", "-aq", "--filter", f"label=nivi.sia={b.name}"])[1].split():
            ad.sh(["docker", "rm", "-f", c])
        if b.twin_services:
            ad.sh([sys.executable, str(SCRIPTS / "xvtwin.py"), "down", rq.req], timeout=300)
        for v in ad.sh(["docker", "volume", "ls", "-q", "--filter", f"name=^{b.name}-"])[1].split():
            ad.sh(["docker", "volume", "rm", v])      # bench-own volumes only (named <bench>-...)
        ad.sh(["docker", "network", "rm", b.network])
        import diskguard
        for i in b.images:
            diskguard.remove_image(i)          # the factory's one image remover (bench tags only)
        b.meta.update({"ecus": {}, "images": [], "twin_services": [], "down_at": now(), "router_host": None,
                       "router_net": None})
        b.images, b.twin_services = [], set()
        b.save()
        print(f"bench {b.name}: removed (containers, network, images)")
        return 0
    # up
    if pi_reachable():
        sys.exit("refused: the Pi is reachable (constitution v1.3: no factory runtime work)")
    po = a.po_go or (rq.cfg.get("sia") or {}).get("standing_po_go")
    if not po or re.search(r"autonom", str(po), re.I):
        sys.exit("refused: a bench copies existing ECUs (constitution 3c): give --po-go \"<PO name + date>\" after the PO "
                 "said go (never the autonomous policy); read-only live probes need no bench (sia.py probe --where live)")
    for kv in a.app or []:
        e, d = kv.split("=", 1)
        b.apps.setdefault(e, []).append(Path(d).expanduser())
    for kv in a.release or []:
        e, d = kv.split("=", 1)
        b.releases[e] = Path(d).expanduser()
    for kv in a.image or []:
        e, d = kv.split("=", 1)
        b.image_override[e] = d
    ad.sh(["docker", "network", "create", "--label", f"nivi.sia={b.name}", b.network])
    b.meta.update({"po_go": po, "up_at": now(), "ecus": b.meta.get("ecus") or {},
                   "releases": {e: str(d) for e, d in b.releases.items()}, "image_override": b.image_override})
    m = load_map(rq)
    want = a.ecu or [e for e, d in m["ecus"].items() if d["can_bench"]]
    if a.router or any(rq.adapter(e).s.get("companions") or rq.adapter(e).s.get("bench_copy") for e in want):
        print(f"  router: {b.ensure_router()} (bench only)")
    for e in want:
        ap = rq.adapter(e)
        try:
            b.meta["ecus"][e] = ap.bench_up(b)
            if ap.s.get("companions"):
                b.meta["ecus"][e]["companions"] = ap.start_companions(b)
            print(f"  {e}: {b.meta['ecus'][e]}")
        except Exception as x:  # noqa: BLE001
            b.meta["ecus"][e] = {"error": str(x)[:300]}
            print(f"  {e}: NOT ON THE BENCH: {x}")
        b.save()
    if b.twin_services:
        p = subprocess.run([sys.executable, str(SCRIPTS / "xvtwin.py"), "up", rq.req, "--with", *sorted(b.twin_services),
                            "--reason", "SIA integration bench (P-006): experiments that would disturb the live stack",
                            "--po-approved", po], capture_output=True, text=True, timeout=3600)
        print("  twin: " + (p.stdout + p.stderr).strip().splitlines()[-1][:200] if (p.stdout + p.stderr).strip() else "  twin: ?")
    b.save()
    bad = [e for e, d in b.meta["ecus"].items() if "error" in d]
    print(f"bench {b.name}: {len(want) - len(bad)} of {len(want)} ECUs up; stand-ins for the rest (sia.py stub)")
    return 1 if bad and len(bad) == len(want) else 0


# ── stub ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def cmd_stub(a):
    rq = Req(a.req)
    m = load_map(rq)
    b = Bench(rq)
    outs = [s for s in m["signals"].values() if s.get("producer") == a.ecu]
    if not outs:
        sys.exit(f"{a.ecu} produces no signal of {rq.req}")
    started = []
    si = [s for s in outs if s.get("someip") and "someip" in transports(rq, a.ecu)]
    if si:
        svc = si[0]["someip"]["service"]
        evs = [f"{x['someip'].get('event')}:{x['someip'].get('eventgroup')}:{x.get('type') or 'float32'}="
               f"{(x.get('range') or [0, 0])[0]}" for x in si if x["someip"].get("service") == svc]
        name = f"{b.name}-stub-{a.ecu}"
        cmd = ["docker", "run", "-d", "--name", name, "--network", b.network, "--label", f"nivi.sia={b.name}",
               "-v", f"{SCRIPTS / 'sia_stub.py'}:/s.py:ro", SNIFF_IMAGE, "sh", "-c",
               "python3 -u /s.py someip --service " + svc + " --major " + str(si[0]["someip"].get("major", 0)) +
               " --port " + str(si[0]["someip"].get("port", 30509)) + " --ip $(hostname -i | cut -d' ' -f1) " +
               " ".join(f"--event {e}" for e in evs) + f" --seconds {a.seconds}"]
        rc, out = ad.sh(cmd)
        started.append(f"someip {svc} ({len(evs)} events) in {name}" if rc == 0 else f"someip stub failed: {out[-200:]}")
    zk = [s for s in outs if s.get("zenoh")]
    if zk:
        router = b.meta.get("router_host") or (json.loads((rq.root / "twin" / "twin.json").read_text()).get("host_router")
                                                if (rq.root / "twin" / "twin.json").exists() else None)
        if a.where != "bench" or not router:
            sys.exit("a Zenoh stand-in publishes only on the bench router (never on the PO's router): bring the bench up "
                     "with a router ECU first (sia.py bench REQ up --ecu xcom-gateway)")
        pubs = [f"--pub={s['zenoh']}={(s.get('range') or [0, 0])[0]}@10" for s in zk]
        lf = open(b.out / f"stub-{a.ecu}-zenoh.log", "w")
        p = subprocess.Popen([sys.executable, str(SCRIPTS / "sia_stub.py"), "zenoh", *pubs, "--connect", router,
                              "--seconds", str(a.seconds)], stdout=lf, stderr=subprocess.STDOUT)
        started.append(f"zenoh {len(zk)} keys (pid {p.pid}) on {router}")
    b.meta.setdefault("stubs", {})[a.ecu] = started
    b.save()
    print(f"stand-in {a.ecu}: " + "; ".join(started))


# ── probes ────────────────────────────────────────────────────────────────────────────────────────────────────────

def zenoh_observe(keys, seconds, endpoint=None):
    """{key: {"n", "rate_hz", "values": [first few]}} for each key, from one Zenoh client (read-only subscriber)."""
    import liverun_drive as ld
    got = collections.defaultdict(list)
    s = ld.zenoh_open(endpoint) if endpoint else ld.zenoh_open()
    subs = [s.declare_subscriber(k, (lambda kk: (lambda m: got[kk].append((time.time(), m.payload.to_string()))))(k))
            for k in keys]
    time.sleep(seconds)
    out = {}
    for k in keys:
        v = got.get(k, [])
        rate = (len(v) - 1) / (v[-1][0] - v[0][0]) if len(v) > 1 and v[-1][0] > v[0][0] else 0.0
        out[k] = {"n": len(v), "rate_hz": round(rate, 1), "values": [x[1][:40] for x in v[:5]]}
    del subs
    try:
        s.close()
    except Exception:  # noqa: BLE001
        pass
    return out


def sniff(container, iface, seconds):
    rc, out = ad.sh(["docker", "run", "--rm", "--network", f"container:{container}", "--cap-add", "NET_RAW",
                     "-v", f"{SCRIPTS / 'someip_sniff.py'}:/s.py:ro", SNIFF_IMAGE, "python3", "-u", "/s.py",
                     "--iface", iface, "--seconds", str(seconds)], timeout=seconds + 90)
    msgs = []
    for ln in out.splitlines():
        try:
            msgs.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return msgs, rc


def hexid(v):
    try:
        return f"0x{int(str(v), 0):04x}"
    except (TypeError, ValueError):
        return None


def judge_someip(h, msgs, ev_path):
    """Fields of one SOME/IP hop against one capture: offer (service, instance, major), subscription (ACK / NACK for
    the eventgroup), event on the wire (event id, payload size = type size)."""
    f, res = h["fields"], {}
    svc, eg, eid = hexid(f.get("service")), hexid(f.get("eventgroup")), hexid(f.get("event"))
    sd = [e | {"src": m["src"], "dst": m["dst"]} for m in msgs if m.get("kind") == "sd" for e in m["entries"]
          if e["service"] == svc]
    offers = [e for e in sd if e["type"] == "OFFER"]
    if offers:
        majors = sorted({e["major"] for e in offers})
        want = int(str(f.get("major", 0)), 0)
        res["offer"] = {"status": "measured", "observed": f"offered by {offers[0]['src'].split(':')[0]}", "evidence": ev_path}
        res["major"] = {"status": "measured" if want in majors else "contradicted", "expected": want,
                        "observed": majors, "evidence": ev_path}
        insts = sorted({int(e["instance"], 16) for e in offers})
        if f.get("instance"):
            res["instance"] = {"status": "measured" if int(str(f["instance"]), 0) in insts else "contradicted",
                               "expected": f["instance"], "observed": insts, "evidence": ev_path}
    else:
        res["offer"] = {"status": "contradicted" if msgs else "assumed", "observed": "no OFFER in the capture"
                        if msgs else "no capture", "evidence": ev_path}
    subs = [e for e in sd if e["type"] == "SUBSCRIBE" and (not eg or e.get("eventgroup") == eg)]
    if subs:              # the subscriber's side of D4: it must subscribe with the contract's major
        want = int(str(f.get("major", 0)), 0)
        sm = sorted({e["major"] for e in subs})
        res["subscriber_major"] = {"status": "measured" if sm == [want] else "contradicted", "expected": want,
                                   "observed": f"SUBSCRIBE with major {sm} from {sorted({e['src'].split(':')[0] for e in subs})}",
                                   "evidence": ev_path}
    acks = [e for e in sd if e["type"] in ("SUBSCRIBE_ACK", "SUBSCRIBE_NACK") and (not eg or e.get("eventgroup") == eg)]
    if acks:
        nack = [e for e in acks if e["type"] == "SUBSCRIBE_NACK"]
        res["subscription"] = {"status": "contradicted" if nack and len(nack) == len(acks) else "measured",
                               "observed": f"{len(acks) - len(nack)} ACK, {len(nack)} NACK for eventgroup {eg}",
                               "evidence": ev_path}
    elif eg:
        res["subscription"] = {"status": "assumed", "observed": f"no SUBSCRIBE_ACK for {eg} in the window (cyclic SD; a "
                               "subscription made before the capture is not repeated)", "evidence": ev_path}
    evs = [m for m in msgs if m.get("kind") == "event" and m["service"] == svc and (not eid or m["method"] == eid)]
    if eid:
        if evs:
            size = SIZES.get(str(f.get("type")))
            ok = size is None or all(m["len"] == size for m in evs)
            res["event"] = {"status": "measured" if ok else "contradicted", "observed":
                            f"{len(evs)} events, payload {sorted({m['len'] for m in evs})} bytes"
                            + (f" (want {size} for {f.get('type')})" if size else ""), "evidence": ev_path}
        else:
            seen = sorted({m["method"] for m in msgs if m.get("kind") == "event" and m["service"] == svc})
            res["event"] = {"status": "assumed" if not msgs else "contradicted",
                            "observed": f"no event {eid} in {len(msgs)} records" +
                            (f"; events of {svc} on the wire: {', '.join(seen[:8])}" if seen else ""), "evidence": ev_path}
    return res


def judge_zenoh(h, obs, ev_path):
    f, res = h["fields"], {}
    o = obs.get(f.get("key")) or {}
    if not o.get("n"):
        return {"key": {"status": "contradicted" if obs else "assumed", "observed": "no sample in the window",
                        "evidence": ev_path}}
    res["key"] = {"status": "measured", "observed": f"{o['n']} samples, {o['rate_hz']} Hz", "evidence": ev_path}
    vals = []
    for v in o["values"]:
        try:
            vals.append(float(str(v).strip().lower().replace("true", "1").replace("false", "0")))
        except ValueError:
            pass
    if f.get("range") and vals:
        lo, hi = f["range"]
        res["range"] = {"status": "measured" if all(lo <= x <= hi for x in vals) else "contradicted",
                        "expected": f["range"], "observed": vals[:5], "evidence": ev_path}
    elif f.get("type") in SIZES and o["values"] and not vals and f.get("type") not in ("bool", "boolean"):
        res["type"] = {"status": "contradicted", "expected": f["type"], "observed": o["values"][:3], "evidence": ev_path}
    return res


def experiments(rq):
    f = rq.p("experiments.yaml")
    return (yaml.safe_load(f.read_text()) or []) if f.exists() else []


def run_experiment(rq, x, where):
    bench = Bench(rq) if where == "bench" else None
    a = rq.adapter(x["ecu"])
    try:
        rc, out = a.exec(x["cmd"], bench)
    except PermissionError as e:
        return {"status": "assumed", "observed": str(e)}
    ev = rq.dir / "evidence" / f"{x['id']}-{where}.txt"
    ev.write_text(f"$ {x['cmd']}\n(rc {rc})\n{out}")
    if x.get("expect"):
        ok = re.search(x["expect"], out, re.M) is not None
        st = "measured" if ok else "contradicted"
    else:
        st = "measured" if rc == 0 else "contradicted"
    return {"status": st, "observed": (out.strip().splitlines() or [""])[-1][:160], "rc": rc, "evidence": str(ev)}


def cmd_probe(a):
    rq = Req(a.req)
    m = load_map(rq)
    bench = Bench(rq) if a.where == "bench" else None
    hs = [h for h in m["hops"] if not a.only or h["id"] in a.only]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    evd = rq.dir / "evidence" / f"probe-{a.where}-{stamp}"
    evd.mkdir(parents=True, exist_ok=True)
    results = {}
    # Zenoh: one subscriber for every key of every zenoh hop
    zk = sorted({h["fields"]["key"] for h in hs if h["transport"] == "zenoh" and h["fields"].get("key")})
    zobs = {}
    if zk:
        ep = None
        if a.where == "bench":
            tj = rq.root / "twin" / "twin.json"
            ep = json.loads(tj.read_text()).get("host_router") if tj.exists() else None
        try:
            zobs = zenoh_observe(zk, a.seconds, ep)
        except Exception as e:  # noqa: BLE001
            zobs = {}
            print(f"  zenoh: not observed ({e})")
        (evd / "zenoh.json").write_text(json.dumps(zobs, indent=1))
    # SOME/IP: one capture per ECU end that has a network namespace (shared by every hop of that ECU)
    caps = {}
    for h in hs:
        if h["transport"] != "someip":
            continue
        for end in (h["fields"].get("offerer"), h["fields"].get("subscriber"), h["from"], h["to"]):
            if not end or end in caps:
                continue
            ns = rq.adapter(end).netns(bench)
            if ns and rq.adapter(end).state(bench)["running"]:
                msgs, _ = sniff(ns[0], ns[1], a.seconds)
                (evd / f"someip-{end}.jsonl").write_text("\n".join(json.dumps(x) for x in msgs))
                caps[end] = (msgs, str(evd / f"someip-{end}.jsonl"))
    for h in hs:
        if h["transport"] == "zenoh":
            results[h["id"]] = judge_zenoh(h, zobs, str(evd / "zenoh.json"))
        elif h["transport"] == "someip":
            pick = [caps[e] for e in (h["to"], h["from"], h["fields"].get("subscriber"), h["fields"].get("offerer"))
                    if e in caps]
            msgs, ev = pick[0] if pick else ([], "no capture: neither end runs with a network namespace")
            results[h["id"]] = judge_someip(h, msgs, ev)
        else:
            results[h["id"]] = {"can_id": {"status": "assumed", "observed": "no CAN probe adapter yet"}}
    xs = {}
    for x in experiments(rq):
        if x.get("where", a.where) == a.where:
            xs[x["id"]] = {**run_experiment(rq, x, a.where), "question": x.get("question"), "ecu": x["ecu"]}
    vc = {"req": rq.req, "where": a.where, "at": now(), "evidence": str(evd), "hops": {}, "experiments": xs}
    for h in m["hops"]:
        fields = {k: {"expected": v, "status": "assumed", "observed": "not probed"} for k, v in h["fields"].items()
                  if v not in (None, "", [])}
        for k, v in (results.get(h["id"]) or {}).items():
            fields[k] = {**fields.get(k, {}), **v}
        vc["hops"][h["id"]] = {"signal": h["signal"], "transport": h["transport"], "from": h["from"], "to": h["to"],
                               "pair": h["pair"], "fields": fields}
    rq.p("verified-contract.yaml").write_text(yaml.safe_dump(vc, sort_keys=False, width=140, allow_unicode=True))
    measured_n = sum(f["status"] == "measured" for d in vc["hops"].values() for f in d["fields"].values())
    if (not rq.p("acceptance.yaml").exists() or a.freeze) and measured_n:     # never freeze an empty acceptance test
        acc = {"req": rq.req, "frozen_at": now(), "where": a.where,
               "pairs": sorted({h["pair"] for h in m["hops"]}),
               "checks": [{"hop": hid, "field": k} for hid, d in vc["hops"].items() for k, f in d["fields"].items()
                          if f["status"] == "measured"] + [{"experiment": k} for k, x in xs.items() if x["status"] == "measured"]}
        rq.p("acceptance.yaml").write_text(yaml.safe_dump(acc, sort_keys=False))
    c = counts(vc)
    print(f"probe {rq.req} ({a.where}): {c['measured']} measured, {c['contradicted']} contradicted, {c['assumed']} assumed"
          f" of {c['total']} fields; {len(xs)} experiments -> {rq.p('verified-contract.yaml')}")
    for hid, d in vc["hops"].items():
        bad = [f"{k}: {f.get('observed')}" for k, f in d["fields"].items() if f["status"] == "contradicted"]
        if bad:
            print(f"  CONTRADICTED {hid} ({d['from']} → {d['to']}): " + "; ".join(str(b)[:120] for b in bad)[:300])
    for k, x in xs.items():
        if x["status"] != "measured":
            print(f"  experiment {k} {x['status'].upper()}: {x.get('question')} -> {x.get('observed')}")
    write_report(rq)
    return 1 if c["contradicted"] else 0


def counts(vc):
    c = collections.Counter()
    for d in (vc.get("hops") or {}).values():
        for f in d["fields"].values():
            c[f["status"]] += 1
    for x in (vc.get("experiments") or {}).values():
        c[x["status"]] += 1
    c["total"] = c["measured"] + c["contradicted"] + c["assumed"]
    return c


def cmd_exp(a):
    rq = Req(a.req)
    xs = experiments(rq)
    xid = a.id or f"X-{len(xs) + 1}"
    x = {"id": xid, "ecu": a.ecu, "cmd": a.cmd, "question": a.question, "where": a.where}
    if a.expect:
        x["expect"] = a.expect
    r = run_experiment(rq, x, a.where)
    print(f"{xid} {r['status'].upper()} ({a.ecu}, {a.where}): {r.get('observed')}  evidence {r.get('evidence', '-')}")
    if a.save:
        xs = [y for y in xs if y["id"] != xid] + [x]
        rq.p("experiments.yaml").write_text(yaml.safe_dump(xs, sort_keys=False))
    return 0 if r["status"] == "measured" else 1


def cmd_accept(a):
    rq = Req(a.req)
    f = rq.p("acceptance.yaml")
    if not f.exists():
        sys.exit("no acceptance.yaml: run `sia.py probe REQ` first (it freezes the measured fields)")
    acc = yaml.safe_load(f.read_text())
    if not acc.get("checks"):
        print("SIA ACCEPTANCE FAIL: the frozen acceptance test has no checks (re-run the spike with the ECUs up)")
        return 1
    a.only, a.freeze = None, False
    cmd_probe(a)
    vc = yaml.safe_load(rq.p("verified-contract.yaml").read_text())
    per = collections.defaultdict(list)
    for c in acc["checks"]:
        if "hop" in c:
            d = vc["hops"].get(c["hop"]) or {}
            st = ((d.get("fields") or {}).get(c["field"]) or {}).get("status", "missing")
            per[d.get("pair", "?")].append((f"{c['hop']}.{c['field']}", st))
        else:
            st = (vc["experiments"].get(c["experiment"]) or {}).get("status", "missing")
            per["experiments"].append((c["experiment"], st))
    rows, bad = [], 0
    for pair, cs in sorted(per.items()):
        fails = [n for n, s in cs if s != "measured"]
        bad += bool(fails)
        rows.append(f"{'PASS' if not fails else 'FAIL'} {pair}: {len(cs) - len(fails)}/{len(cs)}"
                    + (f" (not measured now: {', '.join(fails[:4])})" if fails else ""))
    out = rq.dir / f"acceptance-{a.where}-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    out.write_text("\n".join(rows) + "\n")
    print("\n".join(rows))
    print(f"SIA ACCEPTANCE {'PASS' if not bad else 'FAIL'} ({a.where}): {len(per) - bad} of {len(per)} pairs -> {out}")
    return 1 if bad else 0


# ── boundary desk ─────────────────────────────────────────────────────────────────────────────────────────────────

def qdir(rq, pkg):
    d = rq.ws / "10-teams" / pkg
    d.mkdir(parents=True, exist_ok=True)
    return d


def questions(rq):
    out = []
    for f in sorted((rq.ws / "10-teams").glob("*/*/boundary-q-*.md")) + sorted((rq.ws / "10-teams").glob("*/boundary-q-*.md")):
        t = f.read_text()
        m = re.search(r"^Status:\s*(\w+)", t, re.M)
        out.append({"file": f, "pkg": str(f.parent.relative_to(rq.ws / "10-teams")),
                    "n": int(re.search(r"boundary-q-(\d+)", f.name).group(1)), "status": m.group(1) if m else "open",
                    "q": (re.search(r"^## Question\n+(.+?)(?:\n\n|\Z)", t, re.M | re.S) or [None, ""])[1].strip()})
    return out


def cmd_ask(a):
    rq = Req(a.req)
    d = qdir(rq, a.pkg)
    n = 1 + max([int(re.search(r"(\d+)", f.name).group(1)) for f in d.glob("boundary-q-*.md")] or [0])
    f = d / f"boundary-q-{n}.md"
    f.write_text(f"# Boundary question {a.pkg} #{n}\n\nStatus: open\nAsked: {now()} by {a.by}\n\n## Question\n\n{a.text}\n")
    print(f"asked: {f}")


def cmd_desk(a):
    rq = Req(a.req)
    qs = [q for q in questions(rq) if q["status"] == "open"]
    print(f"boundary desk {rq.req}: {len(qs)} open")
    for q in qs:
        print(f"  {q['pkg']} #{q['n']}: {q['q'][:160]}")


def cmd_answer(a):
    rq = Req(a.req)
    f = qdir(rq, a.pkg) / f"boundary-q-{a.n}.md"
    if not f.exists():
        sys.exit(f"no {f}")
    t = re.sub(r"^Status:\s*\w+", "Status: answered", f.read_text(), count=1, flags=re.M)
    t += (f"\n## Answer (SIA, {now()}, by experiment)\n\n{a.answer}\n\nEvidence: `{a.evidence}`\n")
    if a.fact:
        ff = rq.ws / "10-teams" / "shared" / "facts.md"
        ff.parent.mkdir(parents=True, exist_ok=True)
        with ff.open("a") as fh:
            fh.write(f"- [{now()[:10]} SIA] {a.fact} (evidence {a.evidence})\n")
        t += f"\nFact recorded in `{ff}`.\n"
    if a.lesson:
        lf = rq.ws / "90-harvest" / "sia-lessons.md"
        lf.parent.mkdir(parents=True, exist_ok=True)
        with lf.open("a") as fh:
            fh.write(f"- {a.lesson} — REQ {rq.req} boundary question {a.pkg} #{a.n}, evidence {a.evidence}\n")
        t += "\nLesson candidate added to the harvest.\n"
    if a.contract_change:
        cd = rq.ws / "changes"
        cd.mkdir(exist_ok=True)
        cf = cd / f"CR-draft-sia-{a.pkg.replace('/', '-')}-{a.n}.md"
        cf.write_text(f"# CR draft (SIA): contract change from boundary question {a.pkg} #{a.n}\n\nLane: to be decided by "
                      f"the conductor (fast lane when one team)\n\n## Change\n\n{a.contract_change}\n\n## Evidence\n\n"
                      f"{a.evidence}\n\n## Why\n\n{a.answer}\n")
        t += f"\nContract change -> `{cf}` (the conductor opens the CR; no private agreement between teams).\n"
    f.write_text(t)
    print(f"answered {a.pkg} #{a.n}" + (" · fact" if a.fact else "") + (" · lesson" if a.lesson else "")
          + (" · CR draft" if a.contract_change else ""))


# ── gate + report ─────────────────────────────────────────────────────────────────────────────────────────────────

def summary_line(rq):
    f = rq.p("verified-contract.yaml")
    if not f.exists():
        return None, "interfaces proven: NOT PROBED (no SIA spike)"
    vc = yaml.safe_load(f.read_text())
    c = counts(vc)
    hops_n = len(vc.get("hops") or {})
    proven = sum(1 for d in vc["hops"].values() if d["fields"] and all(x["status"] == "measured" for x in d["fields"].values()))
    return c, (f"interfaces proven: {proven} of {hops_n} hops fully measured; fields {c['measured']} measured, "
               f"{c['assumed']} assumed, {c['contradicted']} contradicted ({vc.get('where')}, {vc.get('at')})")


def cmd_check(a):
    rq = Req(a.req)
    c, line = summary_line(rq)
    openq = [q for q in questions(rq) if q["status"] == "open"]
    print(line + (f"; {len(openq)} boundary question(s) open" if openq else ""))
    if c is None or c["contradicted"]:
        return 1
    if not c["measured"]:
        print("  NOTHING MEASURED: no interface is proven (ECUs down or not reachable): not a pass")
        return 1
    return 0


def write_report(rq):
    m = json.loads(rq.p("map.json").read_text()) if rq.p("map.json").exists() else {"ecus": {}, "hops": []}
    c, line = summary_line(rq)
    out = [f"# SIA spike report {rq.req} ({rq.feature}) — {now()}", "", f"**{line}**", "",
           f"Map: `{rq.p('integration-map.md')}` · contract: `{rq.p('verified-contract.yaml')}` · acceptance: "
           f"`{rq.p('acceptance.yaml')}`", ""]
    if rq.p("verified-contract.yaml").exists():
        vc = yaml.safe_load(rq.p("verified-contract.yaml").read_text())
        out += ["## Findings (contradicted = the contract or the system is wrong: a SYS.3 finding)", ""]
        n = 0
        for hid, d in vc["hops"].items():
            for k, f in d["fields"].items():
                if f["status"] == "contradicted":
                    n += 1
                    out.append(f"- **{hid}** {d['from']} → {d['to']} `{k}`: expected {f.get('expected')}, observed "
                               f"{f.get('observed')} (evidence `{f.get('evidence')}`)")
        for k, x in (vc.get("experiments") or {}).items():
            if x["status"] == "contradicted":
                n += 1
                out.append(f"- **{k}** ({x.get('ecu')}): {x.get('question')} -> {x.get('observed')} (`{x.get('evidence')}`)")
        out += [] if n else ["none"]
        out += ["", "## Assumed (not measured: each one on a route is a readiness finding at A7)", ""]
        am = [f"- {hid} `{k}`: {f.get('observed')}" for hid, d in vc["hops"].items() for k, f in d["fields"].items()
              if f["status"] == "assumed"]
        out += am[:60] or ["none"]
    qs = questions(rq)
    out += ["", f"## Boundary desk ({len(qs)} questions, {sum(q['status'] == 'open' for q in qs)} open)", ""]
    out += [f"- {q['pkg']} #{q['n']} [{q['status']}]: {q['q'][:140]}" for q in qs] or ["none"]
    nb = [e for e, d in m["ecus"].items() if not d.get("can_bench")]
    out += ["", "## Limits", "", f"- ECUs without a bench copy (stand-in from the contract or live read-only): "
            f"{', '.join(nb) or 'none'}"]
    notes = rq.p("spike-notes.md")
    if notes.exists():
        out += ["", "## SIA notes (agent)", "", notes.read_text().strip()]
    rq.p("spike-report.md").write_text("\n".join(out) + "\n")
    return rq.p("spike-report.md")


def cmd_report(a):
    rq = Req(a.req)
    print(f"report: {write_report(rq)}")


# ── selftest (the SIA proves its own probes on real sockets, stand-ins only: no ECU copied, no PO go needed) ──

SELFTEST_SUB = r"""
import socket, struct, sys, time
sys.path.insert(0, "/s")
import sia_stub as st
major = int(sys.argv[1]); me = socket.gethostbyname(socket.gethostname())
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("", 30490)); s.settimeout(0.3)
s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.244.224.245") + socket.inet_aton(me))
end = time.time() + 8
while time.time() < end:
    sub = (struct.pack("!BBBB", 0x06, 0, 0, 0x10) + struct.pack("!HH", 0x0BB8, 1) + bytes([major])
           + (3).to_bytes(3, "big") + struct.pack("!BBH", 0, 0, 1))
    s.sendto(st.sd_message(sub, st.ipv4_option(me, 30509)), ("224.244.224.245", 30490)); time.sleep(1)
"""


def cmd_selftest(a):
    """REQ-002 D4 on real sockets: a stand-in offers 0x0BB8 major 0; a subscriber with major 1 must give
    subscriber_major + subscription CONTRADICTED, one with major 0 must give every field MEASURED."""
    import tempfile
    net = "xvt-sia-selftest"
    tmp = Path(tempfile.mkdtemp())
    (tmp / "sub.py").write_text(SELFTEST_SUB)
    h = {"id": "H", "transport": "someip", "fields": {"service": "0x0BB8", "instance": "1", "major": "0",
                                                      "eventgroup": "1", "event": "0x8001", "type": "float32"}}
    want = {1: {"subscriber_major": "contradicted", "subscription": "contradicted"},
            0: {"offer": "measured", "major": "measured", "subscriber_major": "measured", "subscription": "measured",
                "event": "measured"}}
    ok = True
    for mj in (1, 0):
        ad.sh(["docker", "network", "create", "--label", "nivi.sia=selftest", net])
        try:
            ad.sh(["docker", "run", "-d", "--name", f"{net}-offer", "--network", net, "-v", f"{SCRIPTS}:/s:ro", SNIFF_IMAGE,
                   "sh", "-c", "python3 -u /s/sia_stub.py someip --service 0x0BB8 --major 0 --port 30602 --ip "
                   "$(hostname -i) --event 0x8001:1:float32=1.5 --seconds 20"])
            ad.sh(["docker", "run", "-d", "--name", f"{net}-sub", "--network", net, "-v", f"{SCRIPTS}:/s:ro",
                   "-v", f"{tmp}:/w:ro", SNIFF_IMAGE, "python3", "-u", "/w/sub.py", str(mj)])
            msgs, _ = sniff(f"{net}-offer", "eth0", 8)
        finally:
            ad.sh(["docker", "rm", "-f", f"{net}-offer", f"{net}-sub"])
            ad.sh(["docker", "network", "rm", net])
        got = {k: v["status"] for k, v in judge_someip(h, msgs, "selftest").items()}
        bad = {k: (v, got.get(k)) for k, v in want[mj].items() if got.get(k) != v}
        ok &= not bad
        print(f"  subscriber major {mj}: " + ("as expected" if not bad else f"WRONG {bad}") + f" ({len(msgs)} records)")
    print(f"SIA SELFTEST {'PASS' if ok else 'FAIL'} (D4 replay on real sockets, stand-ins only)")
    return 0 if ok else 1


# ── replay (open-loop trace replay on the bench) ──────────────────────────────────────────────────────────────────

def read_trace(d):
    import gzip
    d = Path(d)
    f = d / "zenoh.jsonl"
    txt = f.read_text() if f.exists() else gzip.open(d / "zenoh.jsonl.gz", "rt").read()
    return sorted((json.loads(x) for x in txt.splitlines() if x.strip()), key=lambda r: r["t"])


def replay_inputs(m, bench_ecus, trace_keys):
    """Trace keys to publish: produced by an ECU that is not on the bench and consumed by one that is."""
    out = []
    for sg in m["signals"].values():
        k = sg.get("zenoh")
        if k in trace_keys and sg.get("producer") not in bench_ecus and set(sg.get("consumers") or []) & set(bench_ecus):
            out.append(k)
    return sorted(out)


def fnum(v):
    if str(v).strip().lower() in ("true", "false"):
        return 1.0 if str(v).strip().lower() == "true" else 0.0
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def step_per_event(events, out, tol, react_s=0.2):
    """A requirement of the form 'each IN event changes OUT by exactly its value, once': events [(t, value)] of the
    input, out [(t, value)] of the output (one time base). Per non-zero event: the OUT value held just before vs the
    value at t+react_s must differ by the event value (± tol), and OUT must not change again before the next event."""
    out = [(t, fnum(v)) for t, v in out if fnum(v) is not None]
    ev = [(t, fnum(v)) for t, v in events if fnum(v)]
    rows = []

    def held(t):
        prev = [v for tt, v in out if tt <= t]
        return prev[-1] if prev else None
    for i, (t, d) in enumerate(ev):
        nxt = ev[i + 1][0] if i + 1 < len(ev) else (out[-1][0] if out else t)
        before, after = held(t), held(t + react_s)
        later = {round(v, 3) for tt, v in out if t + react_s < tt < nxt}
        ok = None not in (before, after) and abs((after - before) - d) <= tol and later <= {round(after, 3)}
        rows.append({"t": round(t, 3), "event": d, "before": before, "after": after,
                     "later_values": sorted(later)[:5], "verdict": "PASS" if ok else "FAIL"})
    v = "NOT RUN" if not rows else ("PASS" if all(r["verdict"] == "PASS" for r in rows) else "FAIL")
    return {"events": rows, "verdict": v}


def window_marks(samples, spec):
    """[(t, id)] from 'ID@KEY>=VALUE' over published samples [(t, key, value)]: ID where the condition starts to
    hold, ID-off where it stops."""
    mid, cond = spec.split("@", 1)
    key, val = re.split(r">=", cond, 1)
    out, on = [], False
    for t, k, v in samples:
        if k != key.strip():
            continue
        x = fnum(v)
        hold = x is not None and x >= float(val)
        if hold != on:
            out.append((t, mid if hold else f"{mid}-off"))
            on = hold
    return out


def back_to_back(ref, rec, tol, shift):
    """ref / rec: [(t, value)] on one time base. A reference sample matches when the recorded (held) value at some
    instant within ±shift differs by <= tol. Returns {n, matched, worst: [(t, ref, best_diff)], verdict}."""
    rec = [(t, fnum(v)) for t, v in rec if fnum(v) is not None]
    worst, matched, n = [], 0, 0
    for t, v in ref:
        x = fnum(v)
        if x is None:
            continue
        n += 1
        prev = [r for r in rec if r[0] <= t - shift][-1:]
        cand = prev + [r for r in rec if t - shift < r[0] <= t + shift]
        best = min((abs(c[1] - x) for c in cand), default=None)
        if best is not None and best <= tol + 1e-9:
            matched += 1
        else:
            worst.append((round(t, 3), x, None if best is None else round(best, 4)))
    return {"n": n, "matched": matched, "worst": worst[:10], "unmatched": len(worst),
            "verdict": "PASS" if n and matched == n else ("NOT RUN" if not n else "FAIL")}


def cmd_replay(a):
    import liverun_drive as ld
    rq = Req(a.req)
    b = Bench(rq)
    ep = b.meta.get("router_host")
    if not ep:
        sys.exit("no bench router: replay publishes only on the bench (sia.py bench REQ up ... --router)")
    on = [e for e, d in (b.meta.get("ecus") or {}).items() if "error" not in d]
    m = load_map(rq)
    tr = read_trace(a.trace)
    keys = {r["k"] for r in tr}
    inputs = a.inputs or replay_inputs(m, on, keys)
    if not inputs:
        sys.exit(f"nothing to replay: no trace key is an input of the bench ECUs {on}")
    pub_rows = [r for r in tr if r["k"] in inputs]
    record = sorted({s.get("zenoh") for s in m["signals"].values() if s.get("zenoh")} | keys)
    out = b.out / f"replay-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True)
    got, lock = [], __import__("threading").Lock()
    z = ld.zenoh_open(ep)

    def cb(k):
        def f(smp):
            with lock:
                got.append({"t": time.time(), "k": k, "v": smp.payload.to_string()})
        return f
    subs = [z.declare_subscriber(k, cb(k)) for k in record]
    pubs = {k: z.declare_publisher(k) for k in inputs}
    t_start = time.time()
    time.sleep(a.settle)
    t0, w0 = pub_rows[0]["t"], time.time()
    published = []
    for r in pub_rows:
        dt_ = w0 + (r["t"] - t0) - time.time()
        if dt_ > 0:
            time.sleep(dt_)
        pubs[r["k"]].put(str(r["v"]))
        published.append((time.time(), r["k"], r["v"]))
    time.sleep(a.settle)
    t_end = time.time()
    del subs, pubs
    try:
        z.close()
    except Exception:  # noqa: BLE001
        pass
    # own puts come back to our subscribers: keep only keys we did not publish, plus the inputs as published
    rec = [g for g in got if g["k"] not in inputs] + [{"t": t, "k": k, "v": str(v)} for t, k, v in published]
    rec.sort(key=lambda g: g["t"])
    (out / "zenoh.jsonl").write_text("".join(json.dumps(g) + "\n" for g in rec))
    wins = sorted(x for sp_ in a.mark for x in window_marks(published, sp_))
    (out / "marks.jsonl").write_text("".join(json.dumps({"t": t, "id": i}) + "\n" for t, i in
                                             [(t_start, a.scenario), (t_end, "__end__")]))
    if wins:                     # windows judged apart: criteria marks run mark-to-next-mark, the whole run stays one
        (out / "windows").mkdir()
        (out / "windows" / "zenoh.jsonl").write_text((out / "zenoh.jsonl").read_text())
        (out / "windows" / "marks.jsonl").write_text("".join(
            json.dumps({"t": t, "id": "__end__" if i.endswith("-off") else i}) + "\n" for t, i in wins + [(t_end, "__end__")]))
    off = w0 - t0                                   # trace time -> wall time of this replay
    until = min((r["t"] for r in tr if r["k"] == a.b2b_until and fnum(r["v"])), default=None) if a.b2b_until else None
    b2b = {}
    for k in a.b2b:
        ref = [(r["t"] + off, r["v"]) for r in tr if r["k"] == k and (until is None or r["t"] < until)]
        b2b[k] = back_to_back(ref, [(g["t"], g["v"]) for g in rec if g["k"] == k], a.tol, a.shift_ms / 1000)
        if until is not None:
            b2b[k]["window"] = f"up to the first non-zero {a.b2b_until} ({round(until - t0, 3)} s into the trace)"
    steps = {}
    for spec in a.step_per_event:
        ik, ok_ = spec.split("=", 1)
        steps[spec] = step_per_event([(g["t"], g["v"]) for g in rec if g["k"] == ik],
                                     [(g["t"], g["v"]) for g in rec if g["k"] == ok_], a.tol)
    cnt = collections.Counter(g["k"] for g in rec)
    meta = {"req": rq.req, "trace": str(a.trace).replace(str(Path.home()), "~"), "scenario": a.scenario, "at": now(),
            "bench": b.name, "router": ep, "ecus": on, "inputs": inputs, "published": len(published),
            "duration_s": round(t_end - t_start, 1), "recorded": dict(cnt), "b2b": b2b, "step_per_event": steps,
            "tolerance": {"value": a.tol, "shift_ms": a.shift_ms}}
    crit = {}
    uc = rq.uc_file()
    if uc:
        rcs = []
        for d, windowed in ((out, False), (out / "windows", True)):
            if not d.exists():
                continue
            p = subprocess.run([sys.executable, str(SCRIPTS / "criteria.py"), "judge", str(uc), "--run", str(d),
                                "--json", str(d / "criteria.json")], capture_output=True, text=True, timeout=120)
            rcs.append(p.returncode)
            if (d / "criteria.json").exists():
                for r in json.loads((d / "criteria.json").read_text()).get("results", []):
                    if r.get("scenario") == a.scenario and (r["mark"] != a.scenario) == windowed:
                        crit[f"{r['criterion']}@{r['mark']}"] = r["verdict"]
        meta["criteria"], meta["criteria_rc"] = crit, rcs
    (out / "replay.json").write_text(json.dumps(meta, indent=1))
    print(f"replay {a.scenario}: {len(published)} samples of {len(inputs)} inputs in {meta['duration_s']} s -> "
          f"{out.relative_to(rq.ws)}")
    for k in sorted(set(record) - set(inputs)):
        if cnt.get(k):
            print(f"  recorded {k}: {cnt[k]}")
    for k, r in b2b.items():
        print(f"  b2b {k}: {r['verdict']} ({r['matched']}/{r['n']} within {a.tol} / {a.shift_ms:g} ms)")
    for k, r in steps.items():
        print(f"  once-per-event {k}: {r['verdict']} " +
              ", ".join(f"{e['event']:+g}: {e['before']}->{e['after']}" for e in r["events"]))
    for c, v in sorted(crit.items()):
        print(f"  {c}: {v}")
    bad = [v for v in list(crit.values()) + [r["verdict"] for r in list(b2b.values()) + list(steps.values())]
           if v != "PASS"]
    return 1 if bad else 0


def replay_checks(meta):
    """{check: misses} of one replay.json (b2b: unmatched samples; once-per-event and criteria: 0 pass / 1 not)."""
    out = {f"b2b {k}": r["n"] - r["matched"] if r["n"] else 1 for k, r in (meta.get("b2b") or {}).items()}
    out.update({f"once {k}": 0 if r["verdict"] == "PASS" else 1 for k, r in (meta.get("step_per_event") or {}).items()})
    out.update({c: 0 if v == "PASS" else 1 for c, v in (meta.get("criteria") or {}).items()})
    return out


def delta_verdict(cand, base, own=()):
    """Baseline-delta rule (PO): a check passes when the candidate never misses, or misses no more than the untouched
    baseline does on the same bench (worst run vs worst run). `own` checks are judged on the candidate alone (a
    requirement the baseline is known not to meet, e.g. an accepted deviation)."""
    rows = {}
    for c in sorted({k for m in cand for k in m}):
        cv = [m.get(c, 1) for m in cand]
        bv = [m.get(c) for m in base if c in m]
        if max(cv) == 0:
            v = "PASS"
        elif any(c.startswith(o) or c.endswith(o) for o in own) or not bv:
            v = "FAIL"
        else:
            v = "PASS (= baseline)" if max(cv) <= max(bv) else "FAIL (worse than baseline)"
        rows[c] = {"candidate": cv, "baseline": bv, "verdict": v}
    return rows, ("PASS" if all(r["verdict"].startswith("PASS") for r in rows.values()) else "FAIL")


def cmd_delta(a):
    rq = Req(a.req)
    load = (lambda ds: [json.loads((Path(d) / "replay.json").read_text()) for d in ds])
    cand, base = load(a.runs), load(a.baseline)
    rows, v = delta_verdict([replay_checks(m) for m in cand], [replay_checks(m) for m in base], a.own)
    res = {"req": rq.req, "at": now(), "candidate": [m["ecus"] for m in cand][:1], "baseline": [m["ecus"] for m in base][:1],
           "runs": len(cand), "baseline_runs": len(base), "own": a.own, "checks": rows, "verdict": v}
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1))
    for c, r in rows.items():
        if r["verdict"] != "PASS":
            print(f"  {c}: {r['verdict']} candidate {r['candidate']} baseline {r['baseline']}")
    print(f"delta {len(cand)} runs vs {len(base)} baseline runs: {v} ({sum(r['verdict'] == 'PASS' for r in rows.values())} "
          f"of {len(rows)} checks clean)")
    return 0 if v == "PASS" else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for n in ("map", "desk", "check", "report"):
        sp.add_parser(n).add_argument("req")
    sp.add_parser("selftest")
    b = sp.add_parser("bench")
    b.add_argument("req")
    b.add_argument("action", choices=["up", "down", "status"])
    b.add_argument("--ecu", nargs="*")
    b.add_argument("--po-go")
    b.add_argument("--app", action="append")
    b.add_argument("--release", action="append", help="ECU=DIR: boot ECU from released artefacts (no build)")
    b.add_argument("--image", action="append", help="ECU=IMG or ECU.companion=IMG: the image to run (never retagged)")
    b.add_argument("--router", action="store_true", help="start the bench Zenoh router even without companions")
    r = sp.add_parser("replay")
    r.add_argument("req")
    r.add_argument("--trace", required=True, help="trace folder (zenoh.jsonl[.gz] + marks.jsonl)")
    r.add_argument("--scenario", required=True, help="the §13 scenario id the recording is judged as")
    r.add_argument("--inputs", nargs="*", help="keys to publish (default: trace keys produced off the bench and "
                                               "consumed by a bench ECU)")
    r.add_argument("--mark", action="append", default=[], help="ID@KEY>=VALUE: mark the window where an input holds")
    r.add_argument("--b2b", nargs="*", default=[], help="output keys compared back-to-back with the trace")
    r.add_argument("--b2b-until", help="trace key whose first non-zero sample ends the b2b window (a documented "
                                       "deviation starts there, e.g. an accepted OP)")
    r.add_argument("--step-per-event", action="append", default=[],
                   help="IN=OUT: each non-zero IN event changes OUT by exactly its value, once")
    r.add_argument("--tol", type=float, default=0.05, help="b2b value tolerance")
    r.add_argument("--shift-ms", type=float, default=50, help="b2b time tolerance")
    dl = sp.add_parser("delta")
    dl.add_argument("req")
    dl.add_argument("--runs", nargs="+", required=True, help="replay folders of the candidate")
    dl.add_argument("--baseline", nargs="+", required=True, help="replay folders of the untouched baseline")
    dl.add_argument("--own", nargs="*", default=[], help="checks judged on the candidate alone (prefix or suffix)")
    dl.add_argument("--out")
    r.add_argument("--settle", type=float, default=3, help="seconds recorded before and after the replay")
    s = sp.add_parser("stub")
    s.add_argument("req")
    s.add_argument("--ecu", required=True)
    s.add_argument("--seconds", type=int, default=120)
    s.add_argument("--where", default="bench", choices=["bench"])
    for n in ("probe", "accept"):
        p = sp.add_parser(n)
        p.add_argument("req")
        p.add_argument("--where", default="live", choices=["live", "bench"])
        p.add_argument("--seconds", type=float, default=12)
        if n == "probe":
            p.add_argument("--only", nargs="*")
            p.add_argument("--freeze", action="store_true", help="re-freeze acceptance.yaml from this run")
    e = sp.add_parser("exp")
    e.add_argument("req")
    for k in ("ecu", "cmd", "question"):
        e.add_argument(f"--{k}", required=True)
    e.add_argument("--expect")
    e.add_argument("--where", default="live", choices=["live", "bench"])
    e.add_argument("--id")
    e.add_argument("--save", action="store_true")
    q = sp.add_parser("ask")
    q.add_argument("req")
    q.add_argument("--pkg", required=True)
    q.add_argument("--text", required=True)
    q.add_argument("--by", default="team")
    an = sp.add_parser("answer")
    an.add_argument("req")
    an.add_argument("--pkg", required=True)
    an.add_argument("--n", type=int, required=True)
    an.add_argument("--answer", required=True)
    an.add_argument("--evidence", required=True)
    an.add_argument("--fact")
    an.add_argument("--lesson")
    an.add_argument("--contract-change")
    a = ap.parse_args()
    fn = {"map": cmd_map, "bench": cmd_bench, "stub": cmd_stub, "probe": cmd_probe, "exp": cmd_exp, "accept": cmd_accept,
          "ask": cmd_ask, "desk": cmd_desk, "answer": cmd_answer, "check": cmd_check, "report": cmd_report, "replay": cmd_replay, "delta": cmd_delta,
          "selftest": cmd_selftest}[a.cmd]
    r = fn(a)
    sys.exit(r if isinstance(r, int) else 0)


if __name__ == "__main__":
    main()
