#!/usr/bin/env python3
"""NIVI knowledge lint (2026-11-14, context budget): what the factory writes, its agents must read.

  knowledge_lint.py [--json]        exit 1 on any ERROR

Checks (no LLM):
  E1 guide size     every knowledge/guides/*.md ≤ GUIDE_CAP_KB (phaseb.py); a bigger guide must be split by audience
  E2 role brief     every roles/*.md ≤ ROLE_CAP_KB (each Phase B session reads _common + its role)
  E3 lessons        guides/10-factory-lessons.md has ≤ ACTIVE_CAP active rows (enforced ones move to the archive)
  W1 duplicate fact the same sentence (≥ 90 chars) in two guides: keep one canonical place, link from the other
  W2 audience       a guide in knowledge/guides/ that names conductor-only operations (retire/receipt/owner marker)
                    belongs in knowledge/operator/
Totals per folder are printed, so a harvest can show "knowledge +x KB".
"""
import argparse
import json
import re
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
GUIDE_CAP_KB = 14
ROLE_CAP_KB = 7
ACTIVE_CAP = 25
SENT = re.compile(r"[^.!?\n]{90,}[.!?]")
OPS = re.compile(r"--retire|retired\.json|\.studio-owner|approval-reference")


def sizes(folder):
    return {f: f.stat().st_size for f in sorted((HOME / folder).glob("*.md"))}


def lint(home=HOME):
    global HOME
    HOME = home
    out = []
    for f, n in sizes("knowledge/guides").items():
        if n > GUIDE_CAP_KB * 1024:
            out.append(("ERROR", "E1", f"{f.name}: {n // 1024} KB > {GUIDE_CAP_KB} KB: split it by audience"))
    for f, n in sizes("roles").items():
        if n > ROLE_CAP_KB * 1024:
            out.append(("ERROR", "E2", f"roles/{f.name}: {n // 1024} KB > {ROLE_CAP_KB} KB"))
    les = HOME / "knowledge/guides/10-factory-lessons.md"
    if les.exists():
        t = les.read_text()
        act = t.split("## Active", 1)[1].split("\n## ", 1)[0] if "## Active" in t else t
        rows = [ln for ln in act.splitlines() if re.match(r"\| L-\d+", ln)]
        if len(rows) > ACTIVE_CAP:
            out.append(("ERROR", "E3", f"10-factory-lessons.md: {len(rows)} active lessons > {ACTIVE_CAP}: "
                        "enforce some in code and move them to the archive"))
    seen = {}
    for f in sorted((HOME / "knowledge/guides").glob("*.md")):
        txt = f.read_text()
        for s in {m.group(0).strip() for m in SENT.finditer(txt)}:
            k = re.sub(r"\W+", " ", s.lower()).strip()
            if k in seen and seen[k] != f.name:
                out.append(("WARN", "W1", f"same sentence in {seen[k]} and {f.name}: {s[:80]}…"))
            seen.setdefault(k, f.name)
        if OPS.search(txt):
            out.append(("WARN", "W2", f"{f.name} names conductor-only operations: move them to knowledge/operator/"))
    return out


def totals(home=HOME):
    return {d: sum(p.stat().st_size for p in (home / d).rglob("*.md")) // 1024
            for d in ("knowledge/guides", "knowledge/operator", "knowledge/archive", "roles")
            if (home / d).exists()}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    res, tot = lint(), totals()
    if a.json:
        print(json.dumps({"findings": res, "totals_kb": tot}, indent=1))
    else:
        for lvl, code, msg in res:
            print(f"{lvl:5} {code} {msg}")
        print("totals KB: " + ", ".join(f"{k} {v}" for k, v in tot.items()) + " (agents read guides + roles only)")
        print("KNOWLEDGE LINT " + ("FAIL" if any(r[0] == "ERROR" for r in res) else "PASS"))
    sys.exit(1 if any(r[0] == "ERROR" for r in res) else 0)


if __name__ == "__main__":
    main()
