#!/usr/bin/env python3
"""X-Verse signal catalog: one JSON file every agent reads instead of searching for signals.

NIVI Factory v0.20: the factory owns this generator (it was in xverse-kb), so it works on any PC without the KB. The
autoverse checkout and the base branch come from nivi_paths / config.yaml; the catalog is written to
<factory>/cache/catalog/ (env NIVI_CATALOG_OUT overrides). `install.sh` builds it.

Sources (read from the COMMITTED baseline branch with `git show`, never from the working tree; read-only):
  - autoverse  UseCases/SDV_Hackathon_2026/Architecture/message_map.xlsx   (the ECU × signal map the team keeps)
  - bridges/someip  zenoh-someip-bridge/config/mapping.json                (what the bridge really routes)
  - bridges/carla   examples/signals_config.json                           (what the CARLA bridge provides / consumes)

  signal_catalog.py build              write catalog/signal-catalog.json + catalog/signal-catalog.md (OKF)
  signal_catalog.py show <name|key>    one signal (name, Zenoh key, SOME/IP event id or CAN id)
  signal_catalog.py free               used and next free IDs (SOME/IP event per service, CAN id)
  signal_catalog.py ecu <name>         signals an ECU provides / consumes
"""
import datetime
import hashlib
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO
from pathlib import Path

import os  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

AUTOVERSE = nivi_paths.AUTOVERSE
BRANCH = (nivi_paths._load("config.yaml").get("base_branch") or "HEAD")   # v0.26: the installed pin
OUT = Path(os.environ.get("NIVI_CATALOG_OUT") or nivi_paths.HOME / "cache" / "catalog")
SOURCES = {
    "message_map": (AUTOVERSE, "UseCases/SDV_Hackathon_2026/Architecture/message_map.xlsx"),
    "someip_mapping": (AUTOVERSE / "bridges/someip", "zenoh-someip-bridge/config/mapping.json"),
    "carla_signals": (AUTOVERSE / "bridges/carla", "examples/signals_config.json"),
}
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def git_show(repo, path):
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", BRANCH], capture_output=True, text=True).stdout.strip()
    p = subprocess.run(["git", "-C", str(repo), "show", f"{BRANCH}:{path}"], capture_output=True)
    if p.returncode:
        raise SystemExit(f"cannot read {path} at {BRANCH} in {repo}: {p.stderr.decode()[:200]}")
    return p.stdout, sha


def xlsx_rows(data):
    """First sheet of an .xlsx as a list of {column letter: text} (stdlib only)."""
    z = zipfile.ZipFile(BytesIO(data))
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            ss.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rid = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    first = wb.find("m:sheets", NS)[0]
    target = rid[first.get(REL)].lstrip("/")
    sheet = ET.fromstring(z.read(target if target.startswith("xl/") else "xl/" + target))
    rows = []
    for r in sheet.iter(f"{{{NS['m']}}}row"):
        row = {}
        for c in r.findall("m:c", NS):
            col = re.match(r"[A-Z]+", c.get("r")).group(0)
            v = c.find("m:v", NS)
            if c.get("t") == "s" and v is not None:
                val = ss[int(v.text)]
            elif c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
            else:
                val = v.text if v is not None else None
            if val not in (None, ""):
                row[col] = val.strip()
        rows.append((int(r.get("r")), row))
    return rows


def num(v):
    if v is None:
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except ValueError:
        return v


def from_message_map(data, sha):
    rows = xlsx_rows(data)
    head_i, head = next((i, r) for i, (_, r) in enumerate(rows) if r.get("B") == "Signal")
    col = {v.replace("\n", " "): k for k, v in head.items()}
    ecu_cols = [k for k, v in head.items() if k > col["Provider"] and k < col.get("Zenoh Topic", "K")]
    dt_cols = [k for k, v in head.items() if v == "Data Type"]          # first = CAN raw type, second = physical type
    g = lambda r, name: r.get(col[name]) if name in col else None      # noqa: E731
    out = []
    for line, r in rows[head_i + 1:]:
        if not r.get("B"):
            continue
        s = {"name": r["B"], "provider": g(r, "Provider"),
             "consumers": [head[k].replace("\n", " ") for k in ecu_cols if r.get(k, "").lower() == "x"],
             "description": g(r, "Description"),
             "type": r.get(dt_cols[-1]) if dt_cols else None, "min": num(g(r, "Min")), "max": num(g(r, "Max")),
             "unit": g(r, "Unit"), "sources": [f"message_map.xlsx@{sha} row {line}"]}
        if g(r, "Zenoh Topic"):
            s["zenoh"] = {"key": g(r, "Zenoh Topic")}
        if g(r, "Service ID"):
            s["someip"] = {"service": num(g(r, "Service ID")), "instance": num(g(r, "Instance ID")),
                           "eventgroup": num(g(r, "Event Group")), "event": num(g(r, "Event ID"))}
        if g(r, "MSG ID"):
            s["can"] = {"id": g(r, "MSG ID"), "bytes": g(r, "Bytes"), "bits": g(r, "Bits"),
                        "raw_type": r.get(dt_cols[0]) if len(dt_cols) > 1 else None, "resolution": num(g(r, "Res"))}
        out.append(s)
    return out


def merge(catalog, data_mapping, sha_m, data_carla, sha_c):
    by_key = {s["zenoh"]["key"]: s for s in catalog if s.get("zenoh")}
    issues = []
    m = json.loads(data_mapping)
    for direction, routes in (("zenoh_to_someip", m.get("zenoh_to_someip", [])), ("someip_to_zenoh", m.get("someip_to_zenoh", []))):
        for i, rt in enumerate(routes):
            k = rt.get("zenoh_key")
            s = by_key.get(k)
            if not s:
                s = {"name": k.split("/")[-1], "provider": None, "consumers": [], "zenoh": {"key": k}, "sources": []}
                catalog.append(s)
                by_key[k] = s
                issues.append(f"{k}: routed by the SOME/IP bridge but not in message_map.xlsx")
            route = {"direction": direction, "service": rt.get("service_id"), "instance": rt.get("instance_id"),
                     "eventgroup": rt.get("event_group"), "event": rt.get("event_id"), "major": rt.get("major"),
                     "someip_type": rt.get("someip_type"), "zenoh_type": rt.get("zenoh_type"),
                     "byte_order": rt.get("byte_order"), "scale": rt.get("scale")}
            s.setdefault("bridge_routes", []).append({k2: v for k2, v in route.items() if v is not None})
            s["sources"].append(f"bridges/someip mapping.json@{sha_m} {direction}[{i}]")
            x = s.get("someip")
            if x and (x.get("service"), x.get("event")) != (rt.get("service_id"), rt.get("event_id")):
                issues.append(f"{k}: message_map says service {x.get('service')} event {x.get('event')}, the bridge routes "
                              f"service {rt.get('service_id')} event {rt.get('event_id')} (the bridge is what runs)")
            if x and x.get("eventgroup") is not None and x.get("eventgroup") != rt.get("event_group"):
                issues.append(f"{k}: eventgroup {x.get('eventgroup')} in message_map vs {rt.get('event_group')} in mapping.json")
    c = json.loads(data_carla)
    prov, cons = set(c.get("provided_signals", [])), set(c.get("consumed_signals", []))
    by_name = {s["name"]: s for s in catalog}
    for name, d in c.get("signals", {}).items():
        s = by_name.get(name) or by_key.get(d.get("topic"))
        if not s:
            s = {"name": name, "provider": None, "consumers": [], "zenoh": {"key": d.get("topic")}, "sources": []}
            catalog.append(s)
            issues.append(f"{name}: in the CARLA bridge signals_config.json but not in message_map.xlsx")
        if s.get("zenoh", {}).get("key") != d.get("topic"):
            issues.append(f"{name}: Zenoh key {s.get('zenoh', {}).get('key')} in message_map vs {d.get('topic')} in signals_config.json")
        s["carla_bridge"] = "provides" if name in prov else "consumes" if name in cons else "declared"
        for k in ("type", "min", "max", "unit", "description"):
            src = d.get("data_type" if k == "type" else k)
            if s.get(k) in (None, "") and src is not None:
                s[k] = src
        s["sources"].append(f"bridges/carla signals_config.json@{sha_c} signals.{name}")
    return issues


def used_and_free(catalog):
    services, can = {}, set()
    for s in catalog:
        for x in [s.get("someip")] + s.get("bridge_routes", []):
            if x and x.get("service") is not None:
                e = services.setdefault(str(x["service"]), {"events": set(), "eventgroups": set()})
                if x.get("event") is not None:
                    e["events"].add(x["event"])
                if x.get("eventgroup") is not None:
                    e["eventgroups"].add(x["eventgroup"])
        if s.get("can", {}).get("id"):
            can.add(int(s["can"]["id"], 16) if str(s["can"]["id"]).lower().startswith("0x") else int(s["can"]["id"]))
    used = {k: {"events": sorted(v["events"]), "eventgroups": sorted(v["eventgroups"])} for k, v in sorted(services.items())}
    free = {"next_event_id": {k: max(v["events"]) + 1 for k, v in used.items() if v["events"]},
            "next_can_id": hex(max(can) + 1) if can else None}
    return used, sorted(hex(c) for c in can), free


def build():
    mm, sha_x = git_show(*SOURCES["message_map"])
    mp, sha_m = git_show(*SOURCES["someip_mapping"])
    cs, sha_c = git_show(*SOURCES["carla_signals"])
    cat = from_message_map(mm, sha_x)
    issues = merge(cat, mp, sha_m, cs, sha_c)
    used, can, free = used_and_free(cat)
    keys = sorted(s["zenoh"]["key"] for s in cat if s.get("zenoh", {}).get("key"))
    ecus = sorted({s["provider"] for s in cat if s.get("provider")} | {c for s in cat for c in s.get("consumers", [])})
    doc = {
        "okf": {"okf": "1.0", "id": "xverse-catalog/signal-catalog", "title": "X-Verse signal catalog",
                "source": "xverse-catalog", "source_type": "generated", "retrieved": str(datetime.date.today()),
                "generated_by": "~/xverse-kb/scripts/signal_catalog.py build", "branch": BRANCH,
                "inputs": {k: f"{v[0]}:{v[1]}" for k, v in SOURCES.items()}},
        "note": "GENERATED. Do not edit; change the sources and rebuild. Where the bridge config and message_map "
                "disagree, the bridge config is what runs (see `issues`).",
        "ecus": ecus, "signals": cat, "used_ids": {"someip_services": used, "can_ids": can, "zenoh_keys": keys},
        "free_ids": free, "issues": issues}
    OUT.mkdir(parents=True, exist_ok=True)
    js = json.dumps(doc, indent=1, ensure_ascii=False)
    (OUT / "signal-catalog.json").write_text(js + "\n")
    (OUT / "signal-catalog.md").write_text(render_md(doc, hashlib.sha256(js.encode()).hexdigest()))
    print(f"wrote {OUT / 'signal-catalog.json'}: {len(cat)} signals, {len(ecus)} ECUs, {len(issues)} issues")


def ids_of(s):
    z = s.get("zenoh", {}).get("key", "")
    so = s.get("bridge_routes", [None])[0] or s.get("someip") or {}
    sid = f"{so.get('service')}/{so.get('instance')}/eg{so.get('eventgroup')}/ev{so.get('event')}" if so.get("service") else ""
    return z, sid, s.get("can", {}).get("id", "")


def render_md(doc, sha):
    head = "\n".join(["---", "okf: '1.0'", "id: xverse-catalog/signal-catalog-table", "title: X-Verse signal catalog (table)",
                      "source: xverse-catalog", "source_type: generated",
                      f"url: file://{OUT / 'signal-catalog.json'}", f"path: {OUT / 'signal-catalog.json'}", f"retrieved: '{doc['okf']['retrieved']}'",
                      "tags: [signals, zenoh, someip, can, catalog]", f"sha256: {sha}", "---", ""])
    rows = ["| Signal | Provider | Consumers | Zenoh key | SOME/IP svc/inst/eg/ev | CAN | Type | Range | Unit |",
            "|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(doc["signals"], key=lambda s: s.get("zenoh", {}).get("key", "")):
        z, sid, can = ids_of(s)
        rows.append(f"| {s['name']} | {s.get('provider') or ''} | {', '.join(s.get('consumers', []))} | `{z}` | {sid} | {can} | "
                    f"{s.get('type') or ''} | {s.get('min', '')}..{s.get('max', '')} | {s.get('unit') or ''} |")
    f = doc["free_ids"]
    return (head + "# X-Verse signal catalog\n\nGENERATED from the baseline branch by `signal_catalog.py build`; full detail "
            "(bridge routes, types, byte order, sources) in `signal-catalog.json`.\n\n" + "\n".join(rows) +
            "\n\n## Used and next free IDs\n\n" +
            "\n".join(f"- SOME/IP service {k}: events {v['events']}, eventgroups {v['eventgroups']}; next free event "
                      f"{f['next_event_id'].get(k, '-')}" for k, v in doc["used_ids"]["someip_services"].items()) +
            f"\n- CAN ids: {', '.join(doc['used_ids']['can_ids'])}; next free {f['next_can_id']}\n\n## Issues (sources disagree)\n\n"
            + ("\n".join(f"- {i}" for i in doc["issues"]) or "- none") + "\n")


def load():
    f = OUT / "signal-catalog.json"
    if not f.exists():
        raise SystemExit("no catalog yet: signal_catalog.py build")
    return json.loads(f.read_text())


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"
    if cmd == "build":
        build()
    elif cmd == "show" and len(sys.argv) > 2:
        q = sys.argv[2].lower()
        hits = [s for s in load()["signals"] if q in s["name"].lower() or q in s.get("zenoh", {}).get("key", "").lower()
                or q in json.dumps(s.get("someip", {})) + json.dumps(s.get("bridge_routes", [])) or q == str(s.get("can", {}).get("id", "")).lower()]
        print(json.dumps(hits, indent=1, ensure_ascii=False) if hits else "no such signal")
    elif cmd == "free":
        d = load()
        print(json.dumps({"used": d["used_ids"], "free": d["free_ids"]}, indent=1))
    elif cmd == "ecu" and len(sys.argv) > 2:
        q = sys.argv[2].lower()
        d = load()
        for s in d["signals"]:
            role = "provides" if q in (s.get("provider") or "").lower() else "consumes" if any(q in c.lower() for c in s.get("consumers", [])) else None
            if role:
                print(f"{role:8} {s['name']:<32} {ids_of(s)[0]:<40} {ids_of(s)[1]}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
