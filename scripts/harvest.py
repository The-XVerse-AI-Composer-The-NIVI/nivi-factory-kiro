#!/usr/bin/env python3
"""NIVI Factory v0.22: the self-learning loop. At the end of a request the factory proposes what it learnt, the PO
approves it at H2, and it becomes part of the factory, so every machine gets the same result.

  collect REQ    gather the request's verified material (shared facts, handoff lessons, major review findings, failed
                 and passed system/runtime runs, quality evidence) into <ws>/90-harvest/sources.md (no LLM)
  apply REQ      after the PO approved H2: copy the curator's staged files (<ws>/90-harvest/files/knowledge/...) into
                 the factory and write <ws>/90-harvest/catalogue.yaml as knowledge/catalogue/<ecu>.yaml (merged over
                 config.yaml at load time, config.yaml untouched); then run the factory tests. Cutting the next release stays the PO's command (factory_release.py cut).
  status REQ     what is staged

Only `knowledge/**` can be changed this way (files and learnt ECU catalogue entries); nothing else in the factory.
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

HOME = nivi_paths.HOME
CATALOGUE_KEYS = {"stack", "role", "teams", "references", "gotchas", "status", "replaced_by", "containers", "sia"}
LESSON = re.compile(r"(gotcha|trap|lesson|pitfall|workaround|root cause|learnt|learned|caveat|must not|never )", re.I)
MAX = 60000


def ws_of(req):
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    return Path(st["workspace"])


def collect(req):
    ws = ws_of(req)
    hv = ws / "90-harvest"
    hv.mkdir(exist_ok=True)
    parts = [f"# Harvest sources of {req} (collected by harvest.py, no LLM)\n"]
    facts = ws / "10-teams" / "shared" / "facts.md"
    if facts.exists():
        parts += ["## Shared facts (verified by the crews)\n", facts.read_text()[-12000:], ""]
    lessons = []
    for f in sorted((ws / "10-teams").rglob("handoff*.md")):
        for ln in f.read_text(errors="replace").splitlines():
            if LESSON.search(ln) and len(ln) < 400:
                lessons.append(f"- {f.relative_to(ws)}: {ln.strip()}")
    if lessons:
        parts += ["## Lessons in the handoffs\n", "\n".join(dict.fromkeys(lessons))[:12000], ""]
    majors = []
    for f in sorted((ws / "10-teams").rglob("reviews/*.md")):
        for ln in f.read_text(errors="replace").splitlines():
            if ln.startswith("|") and re.search(r"\|\s*major\s*\|", ln, re.I):
                majors.append(f"- {f.relative_to(ws)}: {ln.strip()[:300]}")
    if majors:
        parts += ["## Major review findings (each one a trap a later crew should not repeat)\n",
                  "\n".join(majors)[:12000], ""]
    for name in ("30-system-verification/runs", "20-ecu-integration/runs"):
        logs = sorted((ws / name).rglob("*.log"))[-30:] if (ws / name).exists() else []
        if logs:
            parts += [f"## {name}: last results\n"] + [f"- {x.relative_to(ws)}: {x.read_text(errors='replace')[-300:]!r}"
                                                         for x in logs[-15:]] + [""]
    q = sorted((ws / "10-teams").rglob("evidence/quality/*/quality.md"))
    if q:
        parts += ["## Quality evidence (latest per package)\n"] + [f"- {x.relative_to(ws)}" for x in q[-10:]] + [""]
    refs = (yaml.safe_load((HOME / "requests" / req / "settings.yaml").read_text()) or {}).get("references") \
        if (HOME / "requests" / req / "settings.yaml").exists() else None
    if refs:
        parts += ["## PO reference folders used by this request (outside the factory: distil, never point to them)\n",
                  "\n".join(f"- {r}" for r in refs), ""]
    (hv / "sources.md").write_text("\n".join(parts)[:MAX])
    print(f"{hv / 'sources.md'}: {len(lessons)} lessons, {len(majors)} major findings")
    return 0


def safe_target(rel):
    p = (HOME / rel).resolve()
    if not str(p).startswith(str((HOME / "knowledge").resolve()) + "/"):
        sys.exit(f"refusing {rel}: harvest may only write under knowledge/")
    return p


GROWTH_KB = 2      # 2026-11-14 context budget: a harvest distils; agent-read knowledge may grow ≤ 2 KB without the PO


def growth(files):
    """Bytes the harvest adds to agent-read knowledge (knowledge/guides, roles are never harvested): new size minus
    current size per target file. Archive and operator files do not count (no agent reads them)."""
    add = 0
    for f in sorted(files.rglob("*")) if files.exists() else []:
        rel = f.relative_to(files)
        if f.is_file() and str(rel).startswith("knowledge/guides/"):
            cur = HOME / rel
            add += f.stat().st_size - (cur.stat().st_size if cur.exists() else 0)
    return add


def apply(req, allow_growth=False):
    ws = ws_of(req)
    st = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
    if not any(a.get("gate") == "H2" for a in st.get("approvals", [])):
        sys.exit(f"{req}: H2 is not approved; the PO approves the harvest together with H2")
    files = ws / "90-harvest" / "files"
    g = growth(files)
    if g > GROWTH_KB * 1024 and not allow_growth:
        sys.exit(f"harvest grows the guides agents read by {g // 1024} KB (> {GROWTH_KB} KB): rewrite the affected "
                 "sections shorter (distil, move history to knowledge/archive/), or the PO passes --allow-growth")
    n = 0
    for f in sorted(files.rglob("*")) if files.exists() else []:
        if f.is_file():
            dst = safe_target(f.relative_to(files))
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dst)
            n += 1
    cat = ws / "90-harvest" / "catalogue.yaml"
    m = 0
    if cat.exists():                    # learnt ECU entries -> knowledge/catalogue/<ecu>.yaml (config.yaml untouched)
        for ecu, e in (yaml.safe_load(cat.read_text()) or {}).items():
            bad = set(e) - CATALOGUE_KEYS
            if bad or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", ecu):
                sys.exit(f"catalogue.yaml {ecu}: invalid name or keys {sorted(bad)}")
            tm = e.get("teams")                      # 0.28.6: same shape as config.yaml ecu_runtime (REQ-002 wrote a list)
            if tm is not None and not (isinstance(tm, dict) and set(tm) <= {"platform", "app"}):
                sys.exit(f"catalogue.yaml {ecu}: teams must be {{platform: [...], app: [...]}}, got {tm!r}")
            for r in e.get("references") or []:      # 0.28.6: a plain path string is a reference too (REQ-002 harvest)
                if not str(r.get("path", "") if isinstance(r, dict) else r).startswith("knowledge/"):
                    sys.exit(f"catalogue.yaml {ecu}: reference {r} must be factory-internal (knowledge/...)")
            dst = safe_target(f"knowledge/catalogue/{ecu}.yaml")
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(yaml.safe_dump(e, sort_keys=False, allow_unicode=True, width=120))
            m += 1
    t = subprocess.run([sys.executable, "-m", "pytest", "-q", str(HOME / "tests" / "test_factory.py")],
                       capture_output=True, text=True)
    kl = subprocess.run([sys.executable, str(HOME / "scripts" / "knowledge_lint.py")], capture_output=True, text=True)
    print(f"applied {n} knowledge files ({g:+d} bytes in guides), {m} catalogue entries; factory tests: "
          f"{(t.stdout.strip() or t.stderr.strip()).splitlines()[-1]}; {kl.stdout.strip().splitlines()[-1]}")
    print("next (PO): review `git diff`, commit, then factory_release.py cut")
    return 0 if t.returncode == 0 else 1


def status(req):
    hv = ws_of(req) / "90-harvest"
    for f in sorted(hv.rglob("*")) if hv.exists() else []:
        if f.is_file():
            print(f.relative_to(hv))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["collect", "apply", "status"])
    ap.add_argument("req")
    ap.add_argument("--allow-growth", action="store_true", help="PO: accept a harvest that grows the guides > 2 KB")
    a = ap.parse_args()
    if a.cmd == "apply":
        return apply(a.req, a.allow_growth)
    return {"collect": collect, "status": status}[a.cmd](a.req)


if __name__ == "__main__":
    sys.exit(main())
