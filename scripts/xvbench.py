#!/usr/bin/env python3
"""NIVI Factory v0.17 (constitution v1.5 rule 3b): the live X-Verse as a READ-ONLY bench for agents and scripts.

One tool so agents spend few tokens: every answer is short, capped and already filtered. Never changes the stack
(no restart, stop, kill, build); lifecycle tests stay with `phaseb.py ecu-bench --lifecycle`.

  xvbench.py status                         Pi off the net? stack containers up? supervisor running? (one screen)
  xvbench.py samples ECU [--refresh]        real evidence of one ECU: start-up log lines, the distinct runtime log
                                            line shapes (one example each), SOME/IP-SD + event summary from the
                                            sniffer. Cached in ~/xverse-factory/cache/bench-samples/<ECU>.md
  xvbench.py logs SVC [--since 60s] [--grep RE] [--max 80]
                                            log lines of a contract service (score-adas, bridge-e2e, …), filtered
  xvbench.py sniff ECU [--seconds 10] [--service 0x0bbb] [--jsonl FILE]
                                            passive SOME/IP capture in the ECU's network namespace; prints a summary
                                            (SD entries, events per service/event with rate and sources)
  xvbench.py try TEST_FILE [--clone DIR] [--env K=V …]
                                            run ONE team ECU bench test script (*/container/*) against the live stack
                                            exactly as B14 does (COMPOSE = xv-compose, lifecycle blocked); prints
                                            the verdict line and the last log lines

ECU names and containers: config.yaml liverun.ecu_runtime; service names: liverun.bench_services.
Exit codes: 0 ok · 2 usage · 3 stack not usable (Pi reachable / ECU not running: use the cached samples)."""
import argparse
import collections
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
SCRIPTS = HOME / "scripts"
CACHE = HOME / "cache" / "bench-samples"
CFG = yaml.safe_load((HOME / "config.yaml").read_text())
LR = CFG.get("liverun") or {}
MAP = dict(LR.get("bench_services") or {})
RUNTIME = LR.get("ecu_runtime") or {}
SNIFF_IMAGE = LR.get("sniffer_image", "python:3.12-alpine")
SHAPE = re.compile(r"0x[0-9a-fA-F]+|\b\d+(\.\d+)?\b")


def sh(cmd, timeout=120, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)


def running():
    return set(sh(["docker", "ps", "--format", "{{.Names}}"]).stdout.split())


def pi_reachable():
    sys.path.insert(0, str(SCRIPTS))
    import liverun
    return liverun.pi_reachable()


def ecu_containers(ecu):
    c = (RUNTIME.get(ecu) or {}).get("containers") or []
    if not c and ecu in MAP:
        c = [MAP[ecu]]
    return c


def svc_of(container):
    return next((s for s, c in MAP.items() if c == container), container)


def env_shim(extra=None):
    return {**os.environ, "COMPOSE": str(SCRIPTS / "xv-compose"), "XV_BENCH_MAP": json.dumps(MAP),
            "XV_ALLOW_LIFECYCLE": "0", "XVBENCH": str(SCRIPTS / "xvbench.py"), **(extra or {})}


def live_logs(svc, since=None):
    cmd = [str(SCRIPTS / "xv-compose"), "logs", "-t"] + (["--since", since] if since else []) + [svc]
    return sh(cmd, timeout=300, env=env_shim()).stdout.splitlines()


def cmd_status(_a):
    up = running()
    pi = pi_reachable()
    sup = sh(["pgrep", "-f", "run_autoverse.py"]).returncode == 0
    print(f"Pi 172.31.42.22: {'REACHABLE (no runtime work, constitution v1.3)' if pi else 'off the network'}")
    print(f"run_autoverse.py supervisor: {'running (lifecycle tests blocked)' if sup else 'not running'}")
    for ecu, rt in sorted(RUNTIME.items()):
        cs = rt.get("containers") or []
        if cs:
            print(f"  {ecu:18} " + ", ".join(f"{c} {'up' if c in up else 'DOWN'}" for c in cs))
    print("bench services: " + ", ".join(f"{s}→{c}" for s, c in sorted(MAP.items())))
    return 0


def sniff(ecu, seconds, out=None):
    """Run someip_sniff.py in a sidecar sharing the ECU container's network namespace; return the messages."""
    cs = [c for c in ecu_containers(ecu) if c in running()]
    if not cs:
        return None, f"ECU {ecu} not running"
    p = sh(["docker", "run", "--rm", "--network", f"container:{cs[0]}", "--cap-add", "NET_RAW",
            "-v", f"{SCRIPTS / 'someip_sniff.py'}:/s.py:ro", SNIFF_IMAGE, "python3", "-u", "/s.py",
            "--seconds", str(seconds)], timeout=seconds + 60)
    if out:
        Path(out).write_text(p.stdout)
    msgs = []
    for ln in p.stdout.splitlines():
        try:
            msgs.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    return msgs, (p.stderr.strip().splitlines() or [""])[-1]


def ips_of(container):
    return set(sh(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}",
                   container]).stdout.split())


def sniff_summary(msgs, seconds, service=None, only_ips=None):
    """only_ips: keep SD entries sent by or to these addresses (the ECU under test), not other ECUs' offers."""
    sd, ev = collections.Counter(), collections.defaultdict(list)
    for m in msgs:
        if m.get("kind") == "sd":
            if only_ips and m["src"].split(":")[0] not in only_ips and m["dst"].split(":")[0] not in only_ips:
                continue
            for e in m["entries"]:
                if service and e["service"] != service:
                    continue
                k = (e["type"], e["service"], e["instance"], e.get("major"), e.get("eventgroup", ""),
                     m["src"].split(":")[0], m["dst"].split(":")[0])
                sd[k] += 1
        elif m.get("kind") in ("event", "method"):
            if service and m["service"] != service:
                continue
            ev[(m["service"], m["method"], m["msg_type"], m["proto"], m["src"], m["dst"])].append(m)
    out = [f"SOME/IP capture {seconds:.0f} s: {len(msgs)} records"]
    if sd:
        out.append("| SD entry | service | instance | major | eventgroup | from | to | count |")
        out.append("|---|---|---|---|---|---|---|---|")
        out += [f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {k[4]} | {k[5]} | {k[6]} | {v} |" for k, v in sorted(sd.items())]
    if ev:
        out.append("| service | event/method | type | proto | from → to | n | rate Hz | payload example |")
        out.append("|---|---|---|---|---|---|---|---|")
        for k, ms in sorted(ev.items()):
            out.append(f"| {k[0]} | {k[1]} | {k[2]} | {k[3]} | {k[4]} → {k[5]} | {len(ms)} | {len(ms) / seconds:.1f} "
                       f"| `{ms[-1].get('payload', '')}` |")
    if not sd and not ev:
        out.append("(no SOME/IP traffic seen)")
    return "\n".join(out)


def shapes(lines, n=40):
    """Distinct log line shapes (digits and hex normalised), the most frequent first, one real example each."""
    c, ex = collections.Counter(), {}
    for ln in lines:
        body = ln.split(" ", 1)[-1] if ln[:4].isdigit() else ln
        body = re.sub(r"^\d{4}[/-]\d\d[/-]\d\d[ T][\d:.]+\s*", "", body)
        k = SHAPE.sub("#", body)[:160]
        c[k] += 1
        ex.setdefault(k, ln[:220])
    return [(v, ex[k]) for k, v in c.most_common(n)]


def cmd_samples(a):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{a.ecu}.md"
    usable = not pi_reachable() and all(c in running() for c in ecu_containers(a.ecu))
    if f.exists() and (not a.refresh or not usable):
        age = (time.time() - f.stat().st_mtime) / 3600
        print(f"(cached {age:.1f} h ago{'; stack not usable now' if not usable else ''}: {f})")
        print(f.read_text())
        return 0
    if not usable:
        print(f"ECU {a.ecu} is not running on the X-Verse (or the Pi is on the net) and there is no cached sample.")
        return 3
    md = [f"# Real bench samples: ECU `{a.ecu}` on the live X-Verse",
          f"Taken {datetime.now(timezone.utc).isoformat(timespec='seconds')} by `xvbench.py samples` (refresh with "
          "`--refresh`). Timestamps: `docker logs -t` RFC 3339 UTC prefix, then the process's own format.", ""]
    for c in ecu_containers(a.ecu):
        svc = svc_of(c)
        lines = live_logs(svc)
        st = sh(["docker", "inspect", "-f", "{{.State.StartedAt}}", c]).stdout.strip()
        md += [f"## `{svc}` (container `{c}`, started {st[:19]}Z): {len(lines)} log lines since start", "",
               "### First 12 lines after the start", "```"] + [ln[:200] for ln in lines[:12]] + ["```", "",
               "### Distinct line shapes (count · one real example)", "```"]
        md += [f"{v:6} {e[:200]}" for v, e in shapes(lines, 25)] + ["```", ""]
    msgs, err = sniff(a.ecu, a.seconds)
    ips = set().union(*[ips_of(c) for c in ecu_containers(a.ecu)]) if ecu_containers(a.ecu) else set()
    md += [f"## SOME/IP on the wire (passive sniffer in the ECU's network namespace; SD entries to/from {', '.join(sorted(ips))})", "",
           sniff_summary(msgs, a.seconds, only_ips=ips) if msgs is not None else f"(sniffer not run: {err})", ""]
    f.write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


def cmd_logs(a):
    rx = re.compile(a.grep, re.I) if a.grep else None
    lines = [ln for ln in live_logs(a.svc, a.since) if not rx or rx.search(ln)]
    for ln in lines[-a.max:]:
        print(ln[:300])
    print(f"({len(lines)} matching lines; showing the last {min(len(lines), a.max)})")
    return 0


def cmd_sniff(a):
    if pi_reachable():
        print("the Pi is on the network: no runtime work (constitution v1.3)")
        return 3
    msgs, err = sniff(a.ecu, a.seconds, a.jsonl)
    if msgs is None:
        print(err)
        return 3
    print(sniff_summary(msgs, a.seconds, a.service))
    return 0


def cmd_try(a):
    if pi_reachable():
        print("the Pi is on the network: no runtime work (constitution v1.3)")
        return 3
    path = Path(a.test_file)
    if not path.is_absolute():
        path = Path(a.clone or ".") / path
    if not path.exists():
        print(f"no such test file: {path}")
        return 2
    extra = dict(kv.split("=", 1) for kv in a.env)
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"xvbench-try-{path.stem}"
    out.mkdir(parents=True, exist_ok=True)
    notes = out / "xv-compose.notes"
    notes.unlink(missing_ok=True)
    p = sh(["bash" if path.suffix == ".sh" else "python3", str(path)], timeout=400, cwd=str(path.parent),
           env=env_shim({"OUT": str(out), "XV_TEST_LOG": str(notes), **extra}), stdin=subprocess.DEVNULL)
    txt = (p.stdout + p.stderr).splitlines()
    verdicts = [ln for ln in txt if re.search(r": (PASS|FAIL)\b", ln)]
    print("\n".join(verdicts) or f"(no verdict line; exit {p.returncode})")
    if notes.exists():
        print("bench notes: " + "; ".join(notes.read_text().split("\n")[:5]))
    print("--- last lines ---")
    print("\n".join(ln[:240] for ln in txt[-12:]))
    return 0 if p.returncode == 0 else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("status")
    p = sp.add_parser("samples"); p.add_argument("ecu"); p.add_argument("--refresh", action="store_true")
    p.add_argument("--seconds", type=float, default=8)
    p = sp.add_parser("logs"); p.add_argument("svc"); p.add_argument("--since"); p.add_argument("--grep")
    p.add_argument("--max", type=int, default=80)
    p = sp.add_parser("sniff"); p.add_argument("ecu"); p.add_argument("--seconds", type=float, default=10)
    p.add_argument("--service"); p.add_argument("--jsonl")
    p = sp.add_parser("try"); p.add_argument("test_file"); p.add_argument("--clone")
    p.add_argument("--env", nargs="*", default=[])
    a = ap.parse_args()
    sys.exit({"status": cmd_status, "samples": cmd_samples, "logs": cmd_logs, "sniff": cmd_sniff,
              "try": cmd_try}[a.cmd](a))


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
