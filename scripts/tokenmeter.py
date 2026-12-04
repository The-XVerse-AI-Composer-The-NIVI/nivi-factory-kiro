#!/usr/bin/env python3
"""NIVI token meter (v0.23): what a request has spent, how fast it is spending now, and what Phase B will still cost.

Read-only and no LLM. It reads the same transcripts the live board already shows:
  - Phase A: the /nivi conductor session and its nivi-* subagents (Claude Code session jsonl), counted from the
    request's `created` time (a conductor session can hold earlier work);
  - Phase B: `<ws>/.phaseb/logs/*.stream.jsonl` (stream-json of each phaseb.py agent session).
Every assistant message carries `timestamp`, `message.id` and `message.usage`; one message spans several jsonl lines
with the same id, so the last usage per id wins. Files are read incrementally (byte offset), so a refresh costs only
the new lines.

Token kinds (Anthropic usage):
  new     = input_tokens + cache_creation_input_tokens   (context sent fresh)
  cached  = cache_read_input_tokens                      (context re-read from the prompt cache; cheaper)
  output  = output_tokens
  context = new + cached  (what phaseb.py's budget counts; `tokens.context` in .phaseb/state.yaml)

Forecast of Phase B: context per work package of the finished requests (their .phaseb/state.yaml tokens / packages)
× this request's package count (from its Phase B state, else from the plan). An estimate, labelled as one.

CLI: tokenmeter.py REQ-nnn [--json]
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

WINDOWS = (60, 300)        # rate windows, seconds
_FILES = {}                # path -> {"off": int, "ino": int, "msgs": {id: (ts, new, cached, out)}}


def _ts(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def messages(path):
    """{message id: (epoch, new, cached, output)} of one transcript, read incrementally."""
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return {}
    rec = _FILES.get(str(p))
    if not rec or rec["ino"] != st.st_ino or st.st_size < rec["off"]:
        rec = _FILES[str(p)] = {"off": 0, "ino": st.st_ino, "msgs": {}}
    if st.st_size > rec["off"]:
        with open(p, "rb") as f:
            f.seek(rec["off"])
            data = f.read()
        end = data.rfind(b"\n") + 1          # keep a half-written last line for the next read
        rec["off"] += end
        for ln in data[:end].splitlines():
            if b'"usage"' not in ln:
                continue
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            if j.get("type") != "assistant":
                continue
            m = j.get("message") or {}
            u = m.get("usage") or {}
            ts = _ts(j.get("timestamp"))
            if not u or ts is None:
                continue
            rec["msgs"][m.get("id") or j.get("uuid")] = (
                ts, u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0),
                u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0))
    return rec["msgs"]


def summarize(files, since=None, until=None, now=None, finished=()):
    """Totals and rates over [(path, phase)]; messages outside [since, until] are dropped.
    finished: [(stream path or None, usage dict)] of Phase B sessions that wrote *.out.json: their totals come from
    that usage (the stream holds only partial output counts); their streams still feed the rates."""
    now = now or time.time()
    done = {str(sp) for sp, _ in finished if sp}
    zero = lambda: {"new": 0, "cached": 0, "output": 0, "context": 0}  # noqa: E731
    tot = {"A": zero(), "B": zero(), "all": zero()}
    win = {w: zero() for w in WINDOWS}
    last = None
    for path, phase in files:
        for ts, new, cached, out in messages(path).values():
            if (since and ts < since) or (until and ts > until):
                continue
            for k in ((phase, "all") if str(path) not in done else ()):
                t = tot[k]
                t["new"] += new
                t["cached"] += cached
                t["output"] += out
                t["context"] += new + cached
            for w in WINDOWS:
                if ts >= now - w:
                    win[w]["new"] += new
                    win[w]["cached"] += cached
                    win[w]["output"] += out
                    win[w]["context"] += new + cached
            last = ts if last is None or ts > last else last
    for _, u in finished:
        new = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
        cached, out = u.get("cache_read_input_tokens", 0), u.get("output_tokens", 0)
        for k in ("B", "all"):
            t = tot[k]
            t["new"] += new
            t["cached"] += cached
            t["output"] += out
            t["context"] += new + cached
    rate = {f"{w}s": {k: round(v / w, 1) for k, v in win[w].items()} for w in WINDOWS}
    return {"total": tot, "rate": rate, "last_message": last, "idle_s": round(now - last) if last else None}


def _phaseb_state(ws):
    p = Path(ws) / ".phaseb" / "state.yaml"
    try:
        return yaml.safe_load(p.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _plan_packages(ws):
    """Rough package count from the A6 plan (lines naming an ECU × team package) when Phase B has not started."""
    p = Path(ws) / "04-readiness" / "plan.md"
    if not p.exists():
        return 0
    n = sum(1 for ln in p.read_text(errors="replace").splitlines()
            if ln.startswith("|") and "/" in ln and ("sw-app" in ln or "SCORE-" in ln or "XV-" in ln or "AP-" in ln))
    return n


def reference(requests_dir, exclude=None):
    """Context per package of the requests whose Phase B finished (H2 done)."""
    out = []
    for st in sorted(Path(requests_dir).glob("REQ-*/state.yaml")):
        try:
            rs = yaml.safe_load(st.read_text()) or {}
        except (OSError, yaml.YAMLError):
            continue
        if rs.get("id") == exclude or not rs.get("workspace"):
            continue
        pb = _phaseb_state(rs["workspace"])
        tok, pk = pb.get("tokens") or {}, len(pb.get("packages") or {})
        if (pb.get("steps") or {}).get("H2") == "done" and tok.get("context") and pk:
            out.append({"req": rs["id"], "context": tok["context"], "output": tok.get("output", 0), "packages": pk})
    return out


def forecast(ws, requests_dir, req, spent_b):
    refs = reference(requests_dir, exclude=req)
    pb = _phaseb_state(ws)
    pk = len(pb.get("packages") or {}) or _plan_packages(ws)
    if not refs:
        return {"phase_b_context": None, "basis": "no finished request to compare with yet"}
    per = sum(r["context"] for r in refs) / sum(r["packages"] for r in refs)
    basis = ", ".join(f"{r['req']} {r['context'] / 1e6:.1f} M / {r['packages']} packages" for r in refs)
    if not pk:
        est = sum(r["context"] for r in refs) / len(refs)
        return {"phase_b_context": round(est), "remaining": round(max(0, est - spent_b)), "packages": None,
                "basis": f"no package count yet (A6 plan): average of {basis}"}
    est = per * pk
    return {"phase_b_context": round(est), "remaining": round(max(0, est - spent_b)), "packages": pk,
            "per_package": round(per), "basis": f"{per / 1e6:.1f} M per package ({basis}) × {pk} packages"}


def meter(req_state, phase_a_files, requests_dir):
    """The board's entry point. req_state: the request's state.yaml dict; phase_a_files: transcript paths."""
    ws = Path(req_state.get("workspace") or "/nonexistent")
    logs = ws / ".phaseb" / "logs"
    files, finished = [(p, "A") for p in phase_a_files], []
    if logs.exists():
        files += [(p, "B") for p in sorted(logs.glob("*.stream.jsonl"))]
        for o in sorted(logs.glob("*.out.json")):
            try:
                u = json.loads(o.read_text()).get("usage") or {}
            except (OSError, ValueError):
                continue
            sp = o.with_name(o.name[:-len(".out.json")] + ".stream.jsonl")
            finished.append((sp if sp.exists() else None, u))
    # a closed request (baselined) stops counting at its last state change: later work in the same session is not its
    hist = req_state.get("history") or []
    until = _ts(hist[-1].get("at")) if req_state.get("state") == "baselined" and hist else None
    s = summarize(files, since=_ts(req_state.get("created")), until=until, finished=finished)
    pb = _phaseb_state(ws)
    s["budget"] = pb.get("token_budget") or (float(req_state.get("budget_m") or 0) * 1e6 or None)
    s["phaseb_state_tokens"] = pb.get("tokens") or {}
    s["forecast"] = forecast(ws, requests_dir, req_state.get("id"), s["total"]["B"]["context"])
    return s


def _first_prompt(p):
    with open(p, errors="replace") as f:
        for ln in f:
            try:
                j = json.loads(ln)
            except ValueError:
                continue
            if j.get("type") == "user":
                c = (j.get("message") or {}).get("content")
                return c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
    return ""


def _phase_a_files(req_state, projects):
    """Same match as the board: nivi-* subagents whose first prompt names the workspace or REQ, and their parents."""
    ws = Path(req_state.get("workspace") or "/nonexistent")
    keys = [str(ws), ws.name, req_state.get("id", "") + " "]
    out = set()
    for meta in Path(projects).glob("*/*/subagents/*.meta.json"):
        try:
            m = json.loads(meta.read_text())
        except (OSError, ValueError):
            continue
        if not str(m.get("agentType", "")).startswith("nivi-"):
            continue
        tj = meta.with_name(meta.name.replace(".meta.json", ".jsonl"))
        if not tj.exists():
            continue
        if any(k in _first_prompt(tj) for k in keys):
            out.add(tj)
            parent = tj.parent.parent.with_suffix(".jsonl")
            if parent.exists():
                out.add(parent)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("req")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--home", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--projects", default=str(Path.home() / ".claude" / "projects"))
    a = ap.parse_args()
    rdir = Path(a.home) / "requests"
    st = yaml.safe_load((rdir / a.req / "state.yaml").read_text()) or {}
    try:
        st.setdefault("budget_m", (yaml.safe_load((rdir / a.req / "settings.yaml").read_text()) or {}).get("budget_m"))
    except OSError:
        pass
    m = meter(st, _phase_a_files(st, a.projects), rdir)
    if a.json:
        print(json.dumps(m, indent=1))
        return 0
    M = lambda v: f"{v / 1e6:.2f} M"  # noqa: E731
    for k in ("A", "B", "all"):
        t = m["total"][k]
        print(f"{'Phase ' + k if k != 'all' else 'Total  '}: context {M(t['context'])} (new {M(t['new'])}, "
              f"cached {M(t['cached'])}), output {M(t['output'])}")
    for w, r in m["rate"].items():
        print(f"rate {w:>4}: {r['context']:,.0f} context tok/s, {r['output']:,.1f} output tok/s")
    f = m["forecast"]
    print("forecast Phase B:", (M(f["phase_b_context"]) + f" (remaining {M(f['remaining'])})")
          if f.get("phase_b_context") else "-", "·", f["basis"])
    if m["budget"]:
        print(f"budget: {M(m['budget'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
