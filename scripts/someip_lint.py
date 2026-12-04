#!/usr/bin/env python3
"""NIVI SOME/IP interface lint: the Zenoh⇄SOME/IP bridge mapping against an ECU's gateway config (P-005, 2026-11-14).

Run it at B2 (interface contract) and B13 (before a live run is offered). Read-only; no LLM.

  someip_lint.py --mapping <mapping.json> --gateway <gateway_mw_someip_config.json> [--json]
  someip_lint.py --from-image zenoh-someip-bridge:latest --gateway <...> [--json]
                 (reads /opt/bridge/config/mapping.json from the image: `docker run --rm --entrypoint cat`)

Checks for every service the bridge maps (`zenoh_to_someip` = the bridge offers, `someip_to_zenoh` = the bridge
subscribes) that the gateway config (S-CORE `service_types[]`) also has (guide 12 §3 contract, S-3, S-6):
  E1 major        the gateway's `service_version_major` is 0: the bridge offers and subscribes with major 0 and
                  vsomeip rejects any other major (REQ-002 D4: 0x0BB8 offered with major 1, every subscription refused)
  E2 event        every event id the bridge maps exists in that gateway service
  E3 eventgroup   the mapping's `event_group` is in that event's `eventgroup_ids`
  E4 instance     the mapping's `instance_id` is one of the gateway's local/remote service instances
  E5 not offered  the ECU consumes (remote instance) an event of a bridge-offered service that the bridge never maps
  W1 extra event  the bridge offers an event the ECU does not consume (harmless; another ECU may consume it)
  I1 other ECU    a mapped service the gateway does not have (it belongs to another ECU)
Exit 1 on any ERROR.
"""
import argparse
import json
import subprocess
import sys

MAPPING_IN_IMAGE = "/opt/bridge/config/mapping.json"
BRIDGE_MAJOR = 0          # the bridge (someip_bridge.cpp) offers and subscribes with major 0 (mapping.json has none)


def mapped_services(mapping):
    """mapping.json → {(service_id, direction): [entries]}; direction 'offer' (zenoh_to_someip) or 'subscribe'."""
    out = {}
    for key, direction in (("zenoh_to_someip", "offer"), ("someip_to_zenoh", "subscribe")):
        for e in mapping.get(key, []):
            out.setdefault((int(e["service_id"]), direction), []).append(e)
    return out


def gateway_services(gateway):
    return {int(s["service_id"]): s for s in gateway.get("service_types", [])}


def lint(mapping, gateway, accept=()):
    """(mapping dict, gateway dict) → [(level, code, message)]. `accept`: {(service, event)} the TRS excludes on
    purpose (e.g. REQ-002 SWR-12 "without event 30602"): reported as INFO, not E2."""
    out = []
    accept = {(int(s), int(e)) for s, e in accept}
    gw = gateway_services(gateway)
    for (sid, direction), entries in sorted(mapped_services(mapping).items()):
        tag = f"service {sid} (0x{sid:04X}, bridge {'offers' if direction == 'offer' else 'subscribes'})"
        svc = gw.get(sid)
        if svc is None:
            out.append(("INFO", "I1", f"{tag}: not in the gateway config (another ECU's service)"))
            continue
        major = svc.get("service_version_major")
        if major != BRIDGE_MAJOR:
            out.append(("ERROR", "E1", f"{tag}: gateway service_version_major {major} ≠ {BRIDGE_MAJOR}, the bridge's "
                                       f"major: every subscription is rejected (guide 12 S-3); set it to "
                                       f"{BRIDGE_MAJOR}"))
        events = {int(ev["event_id"]): ev for ev in svc.get("events", [])}
        insts = {int(i["instance_id"]) for k in ("local_service_instances", "remote_service_instances")
                 for i in svc.get(k, [])}
        for e in entries:
            eid, grp, inst = int(e["event_id"]), int(e["event_group"]), int(e["instance_id"])
            ev = events.get(eid)
            if ev is None:
                if direction == "subscribe" and (sid, eid) in accept:
                    out.append(("INFO", "I2", f"{tag}: event {eid} ({e.get('zenoh_key', '?')}) not offered: accepted "
                                              "exclusion (--accept)"))
                elif direction == "subscribe":
                    out.append(("ERROR", "E2", f"{tag}: event {eid} ({e.get('zenoh_key', '?')}) is not in the gateway "
                                               "service: it never reaches Zenoh"))
                else:
                    out.append(("WARN", "W1", f"{tag}: event {eid} ({e.get('zenoh_key', '?')}) is not consumed by "
                                              "this ECU"))
                continue
            groups = [int(g) for g in ev.get("eventgroup_ids", [])]
            if grp not in groups:
                out.append(("ERROR", "E3", f"{tag}: event {eid} in eventgroup {grp} in the mapping, gateway "
                                           f"eventgroup_ids {groups}"))
            if insts and inst not in insts:
                out.append(("ERROR", "E4", f"{tag}: instance {inst} in the mapping, gateway instances "
                                           f"{sorted(insts)}"))
        if direction == "offer" and svc.get("remote_service_instances"):
            mapped = {int(e["event_id"]) for e in entries}
            for eid in sorted(set(events) - mapped):
                out.append(("ERROR", "E5", f"{tag}: the ECU consumes event {eid} "
                                           f"({events[eid].get('event_name', '?')}) the bridge never offers"))
    return out


def mapping_from_image(image):
    p = subprocess.run(["docker", "run", "--rm", "--entrypoint", "cat", image, MAPPING_IN_IMAGE],
                       capture_output=True, text=True)
    if p.returncode != 0:
        sys.exit(f"cannot read {MAPPING_IN_IMAGE} from {image}: {(p.stderr or p.stdout).strip()[:300]}")
    return json.loads(p.stdout)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--mapping", help="the bridge's mapping.json")
    src.add_argument("--from-image", help="bridge image to read " + MAPPING_IN_IMAGE + " from")
    ap.add_argument("--gateway", required=True, help="the ECU's gateway_mw_someip_config.json")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--accept", action="append", default=[], metavar="SID:EID",
                    help="a mapped event the ECU does not offer on purpose (the TRS says so), e.g. 3000:30602")
    a = ap.parse_args()
    mapping = mapping_from_image(a.from_image) if a.from_image else json.load(open(a.mapping))
    with open(a.gateway) as f:
        res = lint(mapping, json.load(f), [x.split(":") for x in a.accept])
    bad = any(r[0] == "ERROR" for r in res)
    if a.json:
        print(json.dumps({"findings": res, "pass": not bad}, indent=1))
    else:
        for lvl, code, msg in res:
            print(f"{lvl:5} {code} {msg}")
        print("SOMEIP LINT " + ("FAIL" if bad else "PASS"))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
