#!/usr/bin/env python3
"""Token use of a Phase B run, per LLM session and per role (from <workspace>/.phaseb/logs/*.out.json).

  tokens.py <workspace> [<workspace2>]     one run, or two runs side by side (before / after)
"""
import json
import sys
from collections import defaultdict
from pathlib import Path


def load(ws):
    roles = defaultdict(lambda: [0, 0, 0])     # sessions, turns, context tokens (input + cache write + cache read)
    out = 0
    for f in sorted(Path(ws, ".phaseb", "logs").glob("*.out.json")):
        try:
            j = json.loads(f.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        u = j.get("usage") or {}
        ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        if not ctx:
            continue
        role = f.name[4:-len(".out.json")]
        r = roles[role]
        r[0] += 1
        r[1] += j.get("num_turns", 0)
        r[2] += ctx
        out += u.get("output_tokens", 0)
    return roles, out


def main():
    runs = [load(w) for w in sys.argv[1:3]]
    names = sorted(set().union(*[r[0].keys() for r in runs]))
    hdr = "".join(f"{'sessions':>9}{'turns':>7}{'context':>12}" for _ in runs)
    print(f"{'role':<18}{hdr}")
    tot = [[0, 0, 0] for _ in runs]
    for n in names:
        cells = ""
        for i, (roles, _) in enumerate(runs):
            s, t, c = roles.get(n, [0, 0, 0])
            tot[i] = [tot[i][0] + s, tot[i][1] + t, tot[i][2] + c]
            cells += f"{s:>9}{t:>7}{c:>12,}"
        print(f"{n:<18}{cells}")
    print(f"{'TOTAL':<18}" + "".join(f"{s:>9}{t:>7}{c:>12,}" for s, t, c in tot))
    print(f"{'output tokens':<18}" + "".join(f"{'':>16}{o:>12,}" for _, o in runs))
    if len(runs) == 2 and tot[0][2]:
        print(f"\ncontext tokens: {tot[1][2] / tot[0][2]:.0%} of the first run · turns {tot[1][1]} vs {tot[0][1]}")


if __name__ == "__main__":
    main()
