#!/usr/bin/env python3
"""NIVI context report (2026-11-14): where a request's agent context goes, and how much of it is factory knowledge.

  context_report.py REQ [--json]

From `<ws>/.phaseb/events.log` (`LLM n <role> -> … [T turns, ctx X M, out Y k]`) per role: sessions, turns, context
tokens (sum and mean per session), output. From each team's `knowledge.md`: the factory guides it was told to read
(KB, re-read on every turn) and the briefs (`roles/_common.md` + role). The estimate "knowledge share" =
(guides + briefs) × turns ÷ context: the part of the context a shorter knowledge base would save. No LLM.
"""
import argparse
import glob
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME / "scripts"))
LLM = re.compile(r"LLM \d+ (?P<role>[\w-]+) -> \S+ \[(?P<turns>\d+) turns, ctx (?P<ctx>[\d.]+) M, out (?P<out>[\d.]+) k\]")
READ = re.compile(r"^- (/\S+\.md)", re.M)


def ws_of(req):
    import yaml
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(st["workspace"]).expanduser()


def report(ws):
    roles = defaultdict(lambda: {"sessions": 0, "turns": 0, "ctx_M": 0.0, "out_k": 0.0})
    ev = ws / ".phaseb" / "events.log"
    for m in LLM.finditer(ev.read_text(errors="replace") if ev.exists() else ""):
        r = roles[m["role"]]
        r["sessions"] += 1
        r["turns"] += int(m["turns"])
        r["ctx_M"] += float(m["ctx"])
        r["out_k"] += float(m["out"])
    brief = {f.stem: f.stat().st_size for f in (HOME / "roles").glob("*.md")}
    common = brief.get("_common", 0)
    packs = {}
    for k in sorted(ws.glob("10-teams/*/*/knowledge.md")):
        guides = [g for g in READ.findall(k.read_text()) if "/knowledge/" in g]
        packs[str(k.parent.relative_to(ws / "10-teams"))] = sum(Path(f).stat().st_size for g in guides
                                                                  for f in glob.glob(g)) // 1024
    mean_guides = (sum(packs.values()) / len(packs) * 1024) if packs else 0
    out = {}
    for role, r in sorted(roles.items(), key=lambda kv: -kv[1]["ctx_M"]):
        kb = common + brief.get(role, 0) + (mean_guides if role in ("builder", "test-writer") else 0)
        share = (kb / 4 * r["turns"]) / (r["ctx_M"] * 1e6) if r["ctx_M"] else 0      # ~4 bytes per token
        out[role] = {**r, "ctx_M": round(r["ctx_M"], 2), "mean_ctx_M": round(r["ctx_M"] / r["sessions"], 3),
                     "knowledge_KB": round(kb / 1024, 1), "knowledge_share": round(share, 3)}
    return {"roles": out, "packs_guides_KB": packs}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("req")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rep = report(ws_of(a.req))
    if a.json:
        print(json.dumps(rep, indent=1))
        return
    print(f"{'role':18} {'sess':>4} {'turns':>6} {'ctx M':>8} {'mean M':>7} {'out k':>7} {'know KB':>8} {'share':>6}")
    for role, r in rep["roles"].items():
        print(f"{role:18} {r['sessions']:>4} {r['turns']:>6} {r['ctx_M']:>8.2f} {r['mean_ctx_M']:>7.3f} "
              f"{r['out_k']:>7.0f} {r['knowledge_KB']:>8.1f} {r['knowledge_share']:>6.1%}")
    print("guides per team pack (KB): " + ", ".join(f"{k} {v}" for k, v in rep["packs_guides_KB"].items()))
    print("share = factory knowledge re-read per turn / context (estimate, ~4 bytes per token)")


if __name__ == "__main__":
    main()
