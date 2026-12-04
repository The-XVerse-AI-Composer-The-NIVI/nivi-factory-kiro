#!/usr/bin/env python3
"""NIVI journal of a feature (v0.7.1, design §21.7): agents query what they need instead of carrying it in context.

  notes.py q   --ws <spec folder> <word> [<word> ...] [-n 12]   matching facts, lessons and handoff lines
  notes.py add --ws <spec folder> --role <role> "<fact>"         append one verified, reusable fact
  notes.py ref <brief .ref.md> <section words>                   print one section of a brief's reference file

Sources searched by `q`: 10-teams/shared/facts.md (shared facts), 10-teams/*/*/knowledge.md (per-team lessons) and
10-teams/**/handoff*.md (what earlier sessions did). Each hit is one line with its path:line, at most 300 characters,
ranked by how many of the words it contains. No LLM; milliseconds.
"""
import argparse
import datetime as dt
import re
import sys
from pathlib import Path


def sources(ws):
    t = ws / "10-teams"
    yield from [t / "shared" / "facts.md"]
    yield from sorted(t.glob("*/*/knowledge.md"))
    yield from sorted(t.glob("**/handoff*.md"))


def query(ws, words, n):
    words = [w.lower() for w in words if w.strip()]
    hits = []
    for f in sources(ws):
        if not f.exists():
            continue
        for i, ln in enumerate(f.read_text(errors="replace").splitlines(), 1):
            s = ln.strip()
            if len(s) < 8 or s.startswith(("#", "|---")):
                continue
            low = s.lower()
            score = sum(1 for w in words if w in low)
            if score:
                hits.append((score, f.stat().st_mtime, f"{f.relative_to(ws)}:{i}", s[:300]))
    hits.sort(key=lambda h: (-h[0], -h[1]))
    seen, out = set(), []
    for _, _, where, s in hits:
        if s not in seen:
            seen.add(s)
            out.append(f"{where}: {s}")
        if len(out) >= n:
            break
    return out


def add(ws, role, fact):
    f = ws / "10-teams" / "shared" / "facts.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    old = f.read_text() if f.exists() else "# Shared facts (one verified, reusable fact per line)\n"
    fact = " ".join(fact.split())
    if fact.lower() in old.lower():
        return "already recorded"
    f.write_text(old.rstrip("\n") + f"\n- [{dt.date.today()} {role}] {fact}\n")
    return f"added to {f}"


def ref(path, words):
    text = Path(path).read_text(errors="replace")
    parts = re.split(r"(?m)^(?=## )", text)
    want = " ".join(words).lower()
    for p in parts:
        if p.startswith("## ") and want in p.splitlines()[0].lower():
            return p.rstrip()
    heads = [p.splitlines()[0] for p in parts if p.startswith("## ")]
    return f"(no section matching '{want}'; sections: {' · '.join(h[3:] for h in heads)})"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    q = sp.add_parser("q")
    q.add_argument("--ws", required=True)
    q.add_argument("words", nargs="+")
    q.add_argument("-n", type=int, default=12)
    a_ = sp.add_parser("add")
    a_.add_argument("--ws", required=True)
    a_.add_argument("--role", default="agent")
    a_.add_argument("fact")
    r = sp.add_parser("ref")
    r.add_argument("file")
    r.add_argument("words", nargs="+")
    a = ap.parse_args()
    if a.cmd == "q":
        out = query(Path(a.ws).expanduser(), a.words, a.n)
        print("\n".join(out) if out else "(no matching fact, lesson or handoff line)")
    elif a.cmd == "add":
        print(add(Path(a.ws).expanduser(), a.role, a.fact))
    else:
        print(ref(a.file, a.words))
    sys.exit(0)


if __name__ == "__main__":
    main()
