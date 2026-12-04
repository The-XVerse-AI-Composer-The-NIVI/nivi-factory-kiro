#!/usr/bin/env python3
"""NIVI Factory: parse, lint and check UC / TRS Markdown requirement documents.

The Markdown file is the source (design §17). Requirement and signal blocks have a fixed format:

    #### SYS-07 — Short title
    | Attribute | Value |
    |---|---|
    | ECU | `aeb-ecu` |
    ...
    **Requirement:** When <trigger>, the aeb-ecu shall <response> within 10 ms.
    **Rationale:** ...

Subcommands
  lint FILE [--report OUT]       block format + INCOSE / EARS rules (A3q); exit 1 on errors
  check FILE [--report OUT]      UC consistency rules of design §14.2 (A7); exit 1 on errors
  parse FILE [--out OUT.yaml]    generated YAML (never edit it by hand)
  roundtrip FILE                 parse -> render -> compare with the source blocks; exit 1 on drift
"""
import argparse
import re
import sys
from pathlib import Path

import yaml
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

APP_TEAMS = {   # application teams (Layer: Application)
    "sw-app-hmi", "sw-app-cluster-hmi", "sw-app-adas",  # sw-app-adas: ADAS and AD (no separate AD team, PO 2026-11-10)
    "sw-app-vehicle-motion", "sw-app-body",
    "sw-app-diagnostics", "sw-app-connectivity",
}
TEAMS = {       # platform teams (Layer: Platform)
    # Eclipse S-CORE
    "SCORE-COM", "SCORE-PER", "SCORE-CFG", "SCORE-LCM", "SCORE-ORC", "SCORE-LOG", "SCORE-DIAG",
    "SCORE-SEC", "SCORE-TIME", "SCORE-BASE", "SCORE-INT", "SCORE-AI",
    # AUTOSAR Adaptive Platform (the CAPI ECUs), v0.19.24: replaces XV-ADAPTIVE
    "AP-COM", "AP-LCM", "AP-LOG", "AP-SEC", "AP-UCM", "AP-BASE", "AP-INT",
    # X-Verse
    "XV-XCOM", "XV-MCU", "XV-HPC", "XV-SIM", "XV-AAOS",
    # X-Verse vNext (v0.20): Studio providers / realizations; platform XDL, Maestro, X-COM library, Argus
    "XV-STUDIO", "XV-PLATFORM",
}
# v0.19.24: teams the design foresees; a feature that needs one asks the PO first (lint warning CLS-15)
PLANNED_TEAMS = {"XV-OTA", "XV-SAFETY", "AP-PER", "AP-DIAG", "AP-TIME"}
# old team names: still read in old documents (warning CLS-16), not allowed for new packages
LEGACY_TEAMS = {"XV-ADAPTIVE": "the AP-* teams (AP-COM, AP-LCM, AP-LOG, AP-SEC, AP-UCM, AP-BASE, AP-INT)"}
# v0.19.23 (PO, 2026-11-10): the OEM / supplier split of the classification.
#   system requirement (UC, Phase A, the OEM part):  ECU only ("Allocated to")
#   software requirement (TRS, Phase B, the supplier): ECU · Component · Responsible team; the Layer (Application /
#   Platform) is derived from the team and never written.
# The SW architect allocates each SYS to the team(s) that implement it (several teams = one SWR each).
# Older names (IT / SIT / ART / Sub-ART / ITD / feature domain / Teams touched) still parse; on a SYS they are ignored
# (warning CLS-14), on a SWR the old SIT / Sub-ART is read as the Responsible team.
NAME_ALIAS = {"Allocated to": "ECU", "Responsible team": "Team", "Team": "Team",
              "SIT": "Team", "Sub-ART": "Team", "Sub Implementation Team": "Team", "SIT (Sub Implementation Team)": "Team"}
LEGACY_CLASS = {"ART", "IT", "Implementation Team", "IT (Implementation Team)", "Feature domain", "ITD", "ITD(s)",
                "Implementation Team Domain", "ITD (Implementation Team Domain)", "ITD(s) (Implementation Team Domains)",
                "Teams touched", "Teams touched (SITs)", "Teams touched (SIT, Sub Implementation Teams)", "Layer"}
LEGACY_SYS_TEAM = {"SIT", "Sub-ART", "Sub Implementation Team", "SIT (Sub Implementation Team)", "Responsible team", "Team"}
# names shown to people
SHOW = {"ECU": "ECU (Allocated to)", "Team": "Responsible team"}


def stack_owners(doc):
    """Teams per ECU from UC §11.3 (the ECU's stack table): {ecu: {team, ...}} (platform and app teams)."""
    owners, cur = {}, ""
    for _, row in doc["tables"].get("11.3", []):
        if len(row) >= 4 and row[1] != "Layer":
            cur = strip_ticks(row[0]) or cur
            owners.setdefault(cur, set()).update(re.findall(r"\b(?:(?:SCORE|XV|AP)-[A-Z]+|sw-app-[a-z-]+[a-z])\b", row[3]))
    return owners


def ecu_catalog():
    """v0.19.25: the factory ECU catalogue (config.yaml liverun.ecu_runtime): {ecu: {team, ...}} (platform + app teams).
    The minimum to classify an ECU: its stack's platform teams and its app teams."""
    try:
        cfg = nivi_paths.config()          # v0.22: incl. the learnt catalogue (knowledge/catalogue)
    except OSError:
        return {}
    out = {}
    for ecu, v in ((cfg.get("liverun") or {}).get("ecu_runtime") or {}).items():
        tm = (v or {}).get("teams") or {}
        out[ecu] = set(tm.get("platform") or []) | set(tm.get("app") or [])
    return out


def catalog_teams_check(doc):
    """CHK-27: every §11.3 team of an ECU is one of that ECU's teams in the ECU catalogue (error).
    CHK-28: a §3 ECU without a catalogue entry (or without `teams`) cannot be classified yet (warning).
    CHK-32 (v0.21): a §3 ECU the catalogue marks obsolete (warning, names its replacement)."""
    f, cat = [], ecu_catalog()
    if not cat:
        return f
    for e in [x["ecu"] for x in doc["ecus_section3"]]:
        if not cat.get(e):
            f.append(("warning", "CHK-28", f"ECU '{e}' has no entry with `teams` in the ECU catalogue (config.yaml "
                                           "liverun.ecu_runtime): add its stack, platform and app teams"))
    try:                                      # v0.21 CHK-32: an obsolete ECU in a new UC (warning; old UCs keep it)
        runtime = nivi_paths.config().get("liverun", {}).get("ecu_runtime", {}) or {}
    except OSError:
        runtime = {}
    for e in [x["ecu"] for x in doc["ecus_section3"]]:
        if (runtime.get(e) or {}).get("status") == "obsolete":
            f.append(("warning", "CHK-32", f"ECU '{e}' is obsolete in the ECU catalogue; its replacement is "
                                           f"'{runtime[e].get('replaced_by', '?')}' (use it for new work)"))
    for e, teams in stack_owners(doc).items():
        bad = sorted(teams - cat.get(e, teams))
        if bad:
            f.append(("error", "CHK-27", f"§11.3 ECU '{e}': {', '.join(bad)} not on this ECU in the ECU catalogue (its "
                                         f"teams: {', '.join(sorted(cat[e]))}); fix §11.3 or ask the PO to extend the "
                                         "catalogue"))
    return f


def layer_of(team):
    """Layer derived from the responsible team: Application (sw-app-…) or Platform (SCORE-* / XV-*)."""
    t = (team or "").strip().strip("`")
    return "Application" if t in APP_TEAMS else "Platform" if t in TEAMS | PLANNED_TEAMS | set(LEGACY_TEAMS) else ""


TYPES = {"functional", "timing", "interface", "safety", "security", "diagnostic", "constraint"}
STATUSES = {"draft", "in review", "approved", "obsolete"}
REQUIRED = {
    "SYS": ["ECU", "Function", "Type", "ASIL / cyber", "Source", "Verification", "Release", "Status"],
    "SWR": ["ECU", "Component", "Team", "Type", "ASIL / cyber", "Parent",
            "Interface", "Verification", "Status"],
    "SIG": ["Producer", "Consumers", "Type / unit", "Range / resolution", "Cycle / event", "Default / invalid",
            "Timeout behaviour", "ASIL / cyber", "Zenoh key", "SOME/IP", "CAN"],
    "COPY": ["ECU", "Function", "Status"],
}
VAGUE = ["fast", "quickly", "appropriate", "appropriately", "user-friendly", "sufficient", "sufficiently",
         "as possible", "as appropriate", "normally", "approximately", "adequate", "efficient", "robust",
         "easy", "flexible", "minimal", "optimal", "reasonable", "several", "if possible", "if necessary",
         "tbd", "tbc", "etc"]
OPEN_LISTS = ["including but not limited to", "such as", "and so on", "e.g."]
MODALS = ["should", "may", "might", "could", "will", "must"]
TIME_UNITS = r"(ms|s|us|µs|min|h)\b"

BLOCK_RE = re.compile(r"^####\s+((SYS|SWR|SIG)-\d+)\s+[—–-]\s+(.*?)\s*$")
SECTION_RE = re.compile(r"^##\s+(\d+)\.\s+(.*)$")
SUBSECTION_RE = re.compile(r"^###\s+(\d+)\.(\d+)\s+(.*)$")
PLACEHOLDER_RE = re.compile(r"<[^<>\n]{1,80}>")


def strip_ticks(v):
    return v.strip().strip("`").strip()


def cells(line):
    parts = line.strip().strip("|").split("|")
    return [p.strip() for p in parts]


# ───────────────────────── parsing

def parse(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    doc = {"file": str(path), "kind": "TRS" if Path(path).name.startswith("TRS-") else "UC",
           "control": {}, "blocks": [], "tables": {}, "ecus_section3": [], "subsection_ecu": {}}
    section, subsection, sub_title = None, None, ""
    i = 0
    # document control: first table after the H1
    for j, ln in enumerate(lines[:40]):
        if ln.startswith("| Document control"):
            k = j + 2
            while k < len(lines) and lines[k].startswith("|"):
                c = cells(lines[k])
                if len(c) >= 2:
                    doc["control"][c[0]] = re.sub(r"<!--.*?-->", "", c[1]).strip()
                k += 1
            break
    in_comment = False
    while i < len(lines):
        ln = lines[i]
        if "<!--" in ln and "-->" not in ln:
            in_comment = True
        if in_comment:
            if "-->" in ln:
                in_comment = False
            i += 1
            continue
        m = SECTION_RE.match(ln)
        if m:
            section, subsection, sub_title = m.group(1), None, ""
            i += 1
            continue
        m = SUBSECTION_RE.match(ln)
        if m:
            subsection, sub_title = f"{m.group(1)}.{m.group(2)}", m.group(3)
            tick = re.search(r"`([^`]+)`", sub_title)
            if section == "6" and tick:
                doc["subsection_ecu"][subsection] = tick.group(1)
            i += 1
            continue
        # §3 ECU table: first column backticked ids
        if section == "3" and ln.startswith("| `"):
            doc["ecus_section3"].append({"ecu": strip_ticks(cells(ln)[0]), "row": cells(ln), "line": i + 1})
        # generic tables per section (first column values), used by check
        if ln.startswith("|") and section and not ln.startswith("|---"):
            doc["tables"].setdefault(section if not subsection else subsection, []).append((i + 1, cells(ln)))
        m = BLOCK_RE.match(ln)
        if not m and re.match(r"^####\s+(SYS|SWR|SIG)-", ln):
            doc.setdefault("malformed", []).append((i + 1, ln.strip()))
        if m:
            blk = {"id": m.group(1), "kind": m.group(2), "title": m.group(3), "line": i + 1,
                   "section": section, "subsection": subsection, "attrs": {}, "attr_order": [],
                   "requirement": None, "rationale": None, "problems": []}
            if "copy of" in blk["title"]:
                blk["copy"] = True
                cm = re.search(r"copy of (\S+) v([\d.]+)\s+(§[\d.]+)\s+·\s+sha256:(\S+)", blk["title"])
                if cm:
                    blk["copy_of"] = {"uc": cm.group(1), "version": cm.group(2), "section": cm.group(3),
                                      "sha256": cm.group(4)}
            raw = [ln]
            k = i + 1
            while k < len(lines) and not lines[k].strip():
                raw.append(lines[k]); k += 1
            if k < len(lines) and lines[k].startswith("| Attribute"):
                raw.append(lines[k]); k += 1
                if k < len(lines) and lines[k].startswith("|---"):
                    raw.append(lines[k]); k += 1
                while k < len(lines) and lines[k].startswith("|"):
                    raw.append(lines[k])
                    c = cells(lines[k])
                    if len(c) >= 2:
                        blk["attrs"][c[0]] = c[1]
                        blk["attr_order"].append(c[0])
                        if c[0] in NAME_ALIAS and not (blk["kind"] == "SYS" and c[0] in LEGACY_SYS_TEAM):
                            blk["attrs"].setdefault(NAME_ALIAS[c[0]], c[1])   # v0.19.23 names, old ones still read
                    k += 1
            else:
                blk["problems"].append(("error", "BLK-01", "no attribute table directly after the block heading"))
            while k < len(lines) and not lines[k].startswith("#"):
                t = lines[k]
                if t.startswith("**Requirement:**"):
                    blk["requirement"] = t[len("**Requirement:**"):].strip()
                elif t.startswith("**Rationale:**"):
                    blk["rationale"] = t[len("**Rationale:**"):].strip()
                elif t.strip() and blk["requirement"] is not None and blk["rationale"] is None \
                        and not t.startswith("|") and not t.startswith("---") and not t.startswith("<!--"):
                    blk["requirement"] += " " + t.strip()
                if t.strip() == "---":
                    break
                raw.append(t)
                k += 1
            blk["raw"] = "\n".join(raw)
            doc["blocks"].append(blk)
            i = k
            continue
        i += 1
    return doc


def render_block(b):
    out = [f"#### {b['id']} — {b['title']}", "| Attribute | Value |", "|---|---|"]
    out += [f"| {k} | {b['attrs'][k]} |" for k in b["attr_order"]]
    out.append("")
    if b["requirement"] is not None:
        out.append(f"**Requirement:** {b['requirement']}")
    if b["rationale"] is not None:
        out.append(f"**Rationale:** {b['rationale']}")
    return "\n".join(out)


def norm(text):
    keep = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("<!--"):
            continue
        if s.startswith("|"):
            s = "|".join(c.strip() for c in s.split("|"))
            s = re.sub(r"\|-+\|-+\|", "|---|---|", s)
        keep.append(re.sub(r"\s+", " ", s))
    return "\n".join(keep)


# ───────────────────────── lint (A3q)

def ears_subject(text):
    """Return (pattern, subject) or (None, None)."""
    t, pattern, leading = text.strip(), "ubiquitous", []
    while True:
        m = re.match(r"^(When|While|Where|If)\b(.+?),\s*(then\s+)?", t)
        if not m:
            break
        leading.append(m.group(1))
        t = t[m.end():]
    if leading:
        pattern = {"When": "event", "While": "state", "Where": "optional", "If": "unwanted"}[leading[0]]
        if len(set(leading)) > 1:
            pattern = "complex"
    m = re.match(r"^[Tt]he\s+`?([\w.\-/]+)`?\s+shall\b", t)
    if not m:
        return None, None, leading
    return pattern, m.group(1), leading


def lint_block(b, doc):
    p = list(b["problems"])
    kind = "COPY" if b.get("copy") else b["kind"]
    a = b["attrs"]
    for key in REQUIRED[kind]:
        if key not in a:
            p.append(("error", "BLK-02", f"missing attribute '{SHOW.get(key, key)}'"))
        elif not a[key] or a[key] in {"-", "—"} and key not in {"SOME/IP", "CAN", "Interface"}:
            p.append(("error", "BLK-03", f"empty attribute '{key}'"))
    for key, val in a.items():
        if PLACEHOLDER_RE.search(re.sub(r"`[^`]*`", "", val)):
            p.append(("error", "BLK-04", f"placeholder left in '{key}': {val}"))
    if kind in {"SYS", "SWR", "COPY"}:
        ecus = strip_ticks(a.get("ECU", ""))
        if kind in {"SYS", "SWR"} and re.search(r"[,+·/&]|\band\b", ecus):
            p.append(("error", "CLS-13", f"exactly one ECU per requirement (got '{ecus}'): write one requirement per "
                                         "ECU plus a §10 gateway requirement per crossing signal"))
        legacy = sorted(k for k in a if k in LEGACY_CLASS or (kind == "SYS" and k in LEGACY_SYS_TEAM))
        if kind in {"SYS", "SWR"} and legacy:
            p.append(("warning", "CLS-14", f"not used since v0.19.23: {', '.join(legacy)}. A system requirement carries "
                                           "only its ECU; a software requirement its ECU, Component and Responsible team "
                                           "(the Layer follows from the team)"))
        if kind == "SWR":
            team = strip_ticks(a.get("Team", ""))
            if team and not PLACEHOLDER_RE.search(team):
                if team == "NA":
                    p.append(("error", "CLS-11", "a software requirement has exactly one Responsible team (not NA)"))
                elif team in PLANNED_TEAMS:
                    p.append(("warning", "CLS-15", f"{team} is a planned team: the PO must create it first"))
                elif team in LEGACY_TEAMS:
                    p.append(("warning", "CLS-16", f"{team} was split in v0.19.24 into {LEGACY_TEAMS[team]}"))
                elif team not in TEAMS and team not in APP_TEAMS:
                    p.append(("error", "CLS-03", f"unknown Responsible team '{team}'"))
        if kind != "COPY":
            typ = a.get("Type", "").strip()
            if typ and not PLACEHOLDER_RE.search(typ) and typ not in TYPES:
                p.append(("error", "CLS-06", f"unknown type '{typ}'"))
        st = re.sub(r"<!--.*?-->", "", a.get("Status", "")).strip()
        if st and st not in STATUSES:
            p.append(("error", "CLS-07", f"unknown status '{st}'"))
        fn = a.get("Function", "")
        if kind in {"SYS", "COPY"} and fn and not PLACEHOLDER_RE.search(fn) and not re.fullmatch(r"F-\d{2,3}", fn.strip()):
            p.append(("error", "CLS-08", f"function ID must look like F-nn (got '{fn}')"))
        asil = a.get("ASIL / cyber", "")
        if asil and not PLACEHOLDER_RE.search(asil) and not re.fullmatch(
                r"(QM|ASIL [A-D](\([A-D]\))?)\s*/\s*(CS-relevant|not CS-relevant)", asil.strip()):
            p.append(("error", "CLS-09", f"'ASIL / cyber' must be like 'QM / not CS-relevant' (got '{asil}')"))
        if kind in {"SYS", "SWR"}:
            ver = a.get("Verification", "")
            if ver and not PLACEHOLDER_RE.search(ver):
                if not re.search(r"(^|[·\s])(T|A|I|D)([·\s]|$)", ver):
                    p.append(("error", "VER-01", "verification needs a method T / A / I / D"))
                if not re.search(r"\b(SYS\.4|SYS\.5|SWE\.4|SWE\.5|SWE\.6)\b", ver):
                    p.append(("error", "VER-02", "verification needs a level (SYS.4, SYS.5, SWE.4, SWE.5, SWE.6)"))
        ecu = strip_ticks(a.get("ECU", ""))
        if b["kind"] == "SYS" and b["section"] == "6" and b["subsection"] in doc["subsection_ecu"]:
            if ecu != doc["subsection_ecu"][b["subsection"]]:
                p.append(("error", "CON-01", f"ECU '{ecu}' differs from its §{b['subsection']} section ECU "
                                             f"'{doc['subsection_ecu'][b['subsection']]}'"))
        if b["kind"] == "SYS" and b["section"] == "10" and ecu != "xcom-gateway":
            p.append(("error", "CON-02", "§10 gateway requirements must have ECU xcom-gateway"))
        if doc["kind"] == "UC" and doc["ecus_section3"] and ecu and not PLACEHOLDER_RE.search(ecu):
            if ecu not in {e["ecu"] for e in doc["ecus_section3"]}:
                p.append(("error", "CON-03", f"ECU '{ecu}' is not listed in §3"))
        if kind in {"SYS", "SWR"}:
            p += lint_text(b, ecu, doc)
    if kind == "SIG":
        sig_name = re.search(r"`([^`]+)`", b["title"])
        if not sig_name:
            p.append(("error", "SIG-01", "signal heading must name the signal in backticks"))
        prod = strip_ticks(a.get("Producer", ""))
        if doc["ecus_section3"] and prod and not PLACEHOLDER_RE.search(prod) \
                and prod not in {e["ecu"] for e in doc["ecus_section3"]}:
            p.append(("error", "SIG-02", f"producer '{prod}' is not listed in §3"))
        if a.get("Zenoh key") in {"", "—", "-"} and a.get("SOME/IP") in {"", "—", "-"} and a.get("CAN") in {"", "—", "-"}:
            p.append(("error", "SIG-03", "signal needs at least one transport ID (Zenoh key, SOME/IP or CAN)"))
    return p


def lint_text(b, ecu, doc):
    p, text = [], b.get("requirement")
    if text is None:
        return [("error", "TXT-01", "missing '**Requirement:**' line")]
    if PLACEHOLDER_RE.search(re.sub(r"`[^`]*`", "", text)):
        p.append(("error", "TXT-02", "placeholder left in requirement text"))
        return p
    low = text.lower()
    n_shall = len(re.findall(r"\bshall\b", low))
    if n_shall != 1:
        p.append(("error", "INC-01", f"exactly one 'shall' required (found {n_shall})"))
    for mword in MODALS:
        if re.search(rf"\b{mword}\b", low):
            p.append(("error", "INC-02", f"modal verb '{mword}' not allowed; use 'shall'"))
    for v in VAGUE:
        if re.search(rf"(?<![\w-]){re.escape(v)}(?![\w-])", low):
            p.append(("error", "INC-03", f"vague term '{v}'"))
    for o in OPEN_LISTS:
        if o in low:
            p.append(("error", "INC-04", f"open list '{o}'"))
    if "and/or" in low:
        p.append(("error", "INC-05", "'and/or' is ambiguous"))
    after = low.split("shall", 1)[1] if "shall" in low else ""
    if re.search(r"\b(and|or)\b", re.sub(r"`[^`]*`", "", after)):
        p.append(("warning", "INC-06", "'and' / 'or' after 'shall': check this is one requirement, not a bundle"))
    if re.search(r"\b(is|are|be|been)\s+\w+ed\s+by\b", low):
        p.append(("warning", "INC-07", "passive voice; name the acting ECU as subject"))
    pattern, subject, leading = ears_subject(text)
    if pattern is None:
        p.append(("error", "EARS-01", "does not match an EARS pattern: 'The <ECU> shall …' / "
                                      "'When <trigger>, the <ECU> shall …' / 'While …' / 'If …, then …' / 'Where …'"))
    else:
        b["ears"] = pattern
        if ecu and not PLACEHOLDER_RE.search(ecu) and subject.lower() != ecu.lower():
            p.append(("error", "EARS-02", f"subject '{subject}' must be the block's ECU '{ecu}'"))
        if leading and leading[0] == "If" and not re.search(r",\s*then\s+the\b", text):
            p.append(("warning", "EARS-03", "unwanted-behaviour pattern should read 'If …, then the <ECU> shall …'"))
    for m in re.finditer(r"\b(within|after|every|before|for at least|for at most|at least|at most)\s+(\d+(?:\.\d+)?)\s*([^\s,.;]*)", text):
        unit = m.group(3)
        if not re.match(TIME_UNITS, unit) and not re.match(r"(m|km/h|m/s|%|Hz|kHz|bytes?|°|cycles?)\b", unit):
            p.append(("error", "VER-03", f"number '{m.group(2)}' after '{m.group(1)}' has no unit"))
    sig_names = {re.search(r"`([^`]+)`", s["title"]).group(1) for s in doc["blocks"]
                 if s["kind"] == "SIG" and re.search(r"`([^`]+)`", s["title"])}
    if sig_names:
        for ref in re.findall(r"`([a-z][a-z0-9_]+)`", text):
            if ref not in sig_names and ref != ecu and "_" in ref:
                p.append(("warning", "CON-04", f"`{ref}` looks like a signal but is not defined in §4"))
    return p


def lint(doc):
    results, seen = [], {}
    for line, text in doc.get("malformed", []):
        pseudo = {"id": text.split()[1] if len(text.split()) > 1 else "?", "line": line}
        results.append((pseudo, [("error", "BLK-00", f"malformed block heading (expected '#### SYS-nn — Title'): {text}")]))
    if not doc["blocks"] and not doc.get("malformed"):
        results.append(({"id": "—", "line": 0}, [("warning", "BLK-05", "no requirement or signal blocks found")]))
    for b in doc["blocks"]:
        if b["id"] in seen and not b.get("copy"):
            results.append((b, [("error", "ID-01", f"duplicate ID (also line {seen[b['id']]})")]))
        seen.setdefault(b["id"], b["line"])
        results.append((b, lint_block(b, doc)))
    return results


def report_lint(doc, results, out):
    errs = sum(1 for _, ps in results for s, *_ in ps if s == "error")
    warns = sum(1 for _, ps in results for s, *_ in ps if s == "warning")
    n = {k: sum(1 for b in doc["blocks"] if b["kind"] == k) for k in ("SYS", "SWR", "SIG")}
    lines = [f"# Lint report — {Path(doc['file']).name}", "",
             f"Blocks: {n['SYS']} SYS · {n['SWR']} SWR · {n['SIG']} SIG — **{errs} errors, {warns} warnings** "
             f"({'PASS' if errs == 0 else 'FAIL'})", "",
             "| Block | Line | Severity | Rule | Finding |", "|---|---|---|---|---|"]
    for b, ps in results:
        for sev, rule, msg in ps:
            lines.append(f"| {b['id']} | {b['line']} | {sev} | {rule} | {msg.replace('|', '/')} |")
    if errs == 0 and warns == 0:
        lines.append("| — | — | — | — | no findings |")
    text = "\n".join(lines) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    print(text)
    return errs


# ───────────────────────── check (A7, design §14.2)

CATALOG = nivi_paths.SIGNAL_CATALOG_JSON


def _ids(text):
    """(service, eventgroup, event) from a free-text SOME/IP attribute (hex or decimal)."""
    n = lambda m: int(m, 16) if m.lower().startswith("0x") else int(m)  # noqa: E731
    sv = re.search(r"service\s+(0x[0-9a-fA-F]+|\d+)", text)
    eg = re.search(r"event\s*group\s+(0x[0-9a-fA-F]+|\d+)", text)
    ev = re.search(r"(?<!group )\bevent\s+(?:id\s+)?(0x[0-9a-fA-F]+|\d+)", text)
    return (n(sv.group(1)) if sv else None, n(eg.group(1)) if eg else None, n(ev.group(1)) if ev else None)


def catalog_check(doc):
    """CHK-20/21: a SIG's transport IDs must not collide with signals X-Verse already has (signal catalog)."""
    if not CATALOG.exists():
        return [("warning", "CHK-20", f"no signal catalog at {CATALOG}: run `signal_catalog.py build` (or ./install.sh)")]
    import json
    cat = json.loads(CATALOG.read_text())
    owner = {}
    for s in cat["signals"]:
        key = s.get("zenoh", {}).get("key")
        for x in [s.get("someip")] + s.get("bridge_routes", []):
            if x and x.get("service") is not None and x.get("event") is not None:
                owner.setdefault((int(x["service"]), int(x["event"])), set()).add(key)
    f = []
    for b in doc["blocks"]:
        if b["kind"] != "SIG":
            continue
        key = re.sub(r"[`]|\(.*?\)", "", b["attrs"].get("Zenoh key", "")).strip()
        so = b["attrs"].get("SOME/IP", "")
        if not so or so.strip() in ("—", "-", "n/a"):
            continue
        for part in re.split(r"(?i)\.\s+(?=the existing)|;", so):
            if re.search(r"(?i)existing|unchanged", part) and not re.search(r"(?i)new", part):
                continue
            sv, _, ev = _ids(part)
            if sv is None or ev is None:
                continue
            other = owner.get((sv, ev), set()) - {key}
            if other:
                f.append(("error", "CHK-20", f"{b['id']}: SOME/IP service {sv} event {ev} is already used by "
                          f"{', '.join(sorted(o for o in other if o))} (signal catalog); pick a free one: "
                          f"`~/xverse-factory/scripts/signal_catalog.py free`"))
    return f


# Thin system level (v0.7, design §21.6): the UC holds only behaviour visible at the vehicle or ECU boundary; the detail
# goes to the team SWRs. Caps from config.yaml `thin:`; errors when the UC says `SYS profile | thin`, else warnings
# (UCs approved before v0.7 keep working).
THIN = {"sys_per_ecu": 8, "sys_total": 30, "scenarios": 15}
try:
    THIN.update((yaml.safe_load((Path(__file__).resolve().parents[1] / "config.yaml").read_text()) or {}).get("thin") or {})
except Exception:  # noqa: BLE001
    pass
SW_DETAIL = re.compile(r"`[^`]*(::|\(\)|\.(cpp|hpp|h|py|kt|java|rs|json|yaml|bazel)\b)[^`]*`|\b(class|struct|mutex|thread|"
                       r"callback|ring buffer|member variable|unit test|function)\b", re.I)


def thin_check(doc):
    """CHK-22..26: the thin system level."""
    thin = doc["control"].get("SYS profile", "").split()[:1] == ["thin"]
    sev = "error" if thin else "warning"
    f = []
    sys_blocks = [b for b in doc["blocks"] if b["kind"] == "SYS"]
    per = {}
    for b in sys_blocks:
        e = strip_ticks(b["attrs"].get("ECU", ""))
        if e != "xcom-gateway":                  # gateway routes: one per cross-ECU signal, counted by §10.1
            per.setdefault(e, []).append(b["id"])
    for e, ids in sorted(per.items()):
        if len(ids) > THIN["sys_per_ecu"]:
            f.append((sev, "CHK-22", f"ECU '{e}' has {len(ids)} SYS (thin cap {THIN['sys_per_ecu']}): merge requirements "
                      "with the same trigger, move internal behaviour to the team SWRs"))
    if len(sys_blocks) > THIN["sys_total"]:
        f.append((sev, "CHK-23", f"{len(sys_blocks)} SYS in the UC (thin cap {THIN['sys_total']})"))
    rows = [r for _, r in doc["tables"].get("13", []) if r and re.match(r"(SYS-T-\d+|SYS-\d+)", r[0])]
    if len(rows) > THIN["scenarios"]:
        f.append((sev, "CHK-24", f"§13 has {len(rows)} test rows (thin cap {THIN['scenarios']} scenarios): one row per "
                  "scenario, covering every SYS it checks"))
    if thin and rows and not all(r[0].startswith("SYS-T-") for r in rows):
        f.append(("error", "CHK-25", "§13 rows must be scenarios `SYS-T-nn` with a 'Requirements covered' column"))
    for b in sys_blocks:
        m = SW_DETAIL.search(b.get("requirement") or "")
        if m:
            f.append(("warning", "CHK-26", f"{b['id']}: '{m.group(0)}' is software detail; at system level say what is "
                      "visible at the ECU boundary, and let the team SWR say how"))
    return f


def check(doc):
    f = []
    sys_blocks = [b for b in doc["blocks"] if b["kind"] == "SYS"]
    sigs = [b for b in doc["blocks"] if b["kind"] == "SIG"]
    ecus = [e["ecu"] for e in doc["ecus_section3"]]
    sec6 = set(doc["subsection_ecu"].values())
    for e in ecus:
        if e != "xcom-gateway" and e not in sec6:
            f.append(("error", "CHK-01", f"ECU '{e}' in §3 has no §6 subsection"))
    for e in sec6 - set(ecus):
        f.append(("error", "CHK-02", f"§6 subsection ECU '{e}' is not listed in §3"))
    req_text = {b["id"]: (b.get("requirement") or "") for b in sys_blocks}
    for s in sigs:
        m = re.search(r"`([^`]+)`", s["title"])
        if not m:
            continue
        name = m.group(1)
        prod = strip_ticks(s["attrs"].get("Producer", ""))
        cons = [strip_ticks(c) for c in s["attrs"].get("Consumers", "").split(",") if c.strip()]
        mentioning = [b for b in sys_blocks if f"`{name}`" in req_text[b["id"]] or name in req_text[b["id"]]]
        m_ecus = {strip_ticks(b["attrs"].get("ECU", "")) for b in mentioning}
        if prod not in m_ecus:
            f.append(("error", "CHK-03", f"signal {s['id']} `{name}`: no requirement of producer '{prod}' mentions it"))
        for c in cons:
            if c not in m_ecus:
                f.append(("error", "CHK-04", f"signal {s['id']} `{name}`: no requirement of consumer '{c}' mentions it"))
        if any(c != prod for c in cons):
            routed = any(s["id"] in " ".join(row) or name in " ".join(row) for _, row in doc["tables"].get("10.1", []))
            if not routed:
                f.append(("error", "CHK-05", f"cross-ECU signal {s['id']} `{name}` has no §10.1 routing row"))
            if "xcom-gateway" not in m_ecus:
                f.append(("error", "CHK-06", f"cross-ECU signal {s['id']} `{name}` has no §10 gateway requirement"))
    vv = " ".join(" ".join(r) for _, r in doc["tables"].get("13", []))
    for b in sys_blocks:
        if b["id"] not in vv:
            f.append(("error", "CHK-07", f"{b['id']} has no §13 verification entry"))
    for _, row in doc["tables"].get("14", []):
        if row and row[0].startswith("OP-") and row[-1].lower() == "open":
            f.append(("error", "CHK-08", f"open point {row[0]} is still open (§14 must be empty or accepted)"))
    deployed = " ".join(" ".join(r) for _, r in doc["tables"].get("11.1", []))
    for e in ecus:
        if e not in deployed:
            f.append(("error", "CHK-09", f"ECU '{e}' is not deployed in §11.1"))
    comp = " ".join(" ".join(r) for _, r in doc["tables"].get("11.4", []))
    for b in sys_blocks:
        if b["section"] == "6" and b["id"] not in comp:
            f.append(("error", "CHK-10", f"{b['id']} is not realised by a system element in §11.4"))
    stack = doc["tables"].get("11.3", [])
    for _, row in stack:
        if len(row) >= 4 and row[1] and row[1] != "Layer" and not row[3]:
            f.append(("error", "CHK-11", f"§11.3 layer '{row[1]}' has no owning team"))
    fns = {}
    for b in sys_blocks:
        fns.setdefault(b["attrs"].get("Function", ""), set()).add(strip_ticks(b["attrs"].get("ECU", "")))
    f += catalog_check(doc)
    f += catalog_teams_check(doc)
    if doc["kind"] == "UC":
        f += thin_check(doc)
        f += criteria_check(doc)
        f += xdl_check(doc)
    return f


def xdl_check(doc):
    """v0.20: UC §11.7 (XDL realization) against the reference XDL contract (xdl_bridge.py): CHK-29..31."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import xdl_bridge
        return xdl_bridge.uc_findings(doc)
    except Exception as e:  # noqa: BLE001
        return [("warning", "CHK-29", f"§11.7 XDL check not run: {e}")]


def criteria_check(doc):
    """v0.19: the §13 `# nivi-criteria` block (criteria.py lint): executable pass criteria over §4 signals."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import criteria
        return criteria.lint(doc["file"])
    except Exception as e:  # noqa: BLE001
        return [("warning", "CRT-99", f"criteria lint not run: {e}")]


def report_check(doc, findings, out):
    errs = sum(1 for s, *_ in findings if s == "error")
    lines = [f"# Consistency check — {Path(doc['file']).name}", "",
             f"**{errs} errors** ({'PASS' if errs == 0 else 'FAIL'}) — rules of design §14.2", "",
             "| Severity | Rule | Finding |", "|---|---|---|"]
    lines += [f"| {s} | {r} | {m} |" for s, r, m in findings] or ["| — | — | no findings |"]
    text = "\n".join(lines) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
    print(text)
    return errs


# ───────────────────────── generated YAML

def to_yaml(doc):
    def clean(b):
        d = {"id": b["id"], "title": b["title"], "section": b["subsection"] or b["section"], "line": b["line"]}
        d.update({k: strip_ticks(v) for k, v in b["attrs"].items()})
        if b.get("requirement") is not None:
            d["requirement"] = b["requirement"]
        if b.get("rationale") is not None:
            d["rationale"] = b["rationale"]
        if b.get("ears"):
            d["ears"] = b["ears"]
        if b.get("copy_of"):
            d["copy_of"] = b["copy_of"]
        return d
    return {
        "generated_from": Path(doc["file"]).name,
        "warning": "GENERATED from the Markdown source. Do not edit.",
        "control": doc["control"],
        "ecus": [e["ecu"] for e in doc["ecus_section3"]],
        "signals": [clean(b) for b in doc["blocks"] if b["kind"] == "SIG"],
        "requirements": [clean(b) for b in doc["blocks"] if b["kind"] in ("SYS", "SWR")],
    }


# ───────────────────────── context-lean views (read the UC by pointer, never whole)

UC_BUDGET_KB = 70           # a UC above this is a smell: merge requirements, shorten prose (design §21)


def index(doc, kind=None):
    """One line per block (ID, line, section, ECU, team (SWR only), title) plus the section map with line numbers."""
    lines = Path(doc["file"]).read_text(encoding="utf-8").splitlines()
    secs = [f"{i}: {ln.strip('# ').strip()[:60]}" for i, ln in enumerate(lines, 1)
            if SECTION_RE.match(ln) or SUBSECTION_RE.match(ln)]
    rows = [f"{b['id']} | {b['line']} | {b['subsection'] or b['section']} | "
            f"{strip_ticks(b['attrs'].get('ECU', b['attrs'].get('Producer', '')))} | "
            f"{strip_ticks(b['attrs'].get('Team', ''))} | {b['title'][:70]}"
            for b in doc["blocks"] if not kind or b["kind"] == kind]
    return ("sections (line: title): " + " · ".join(secs) +
            "\n\nID | line | § | ECU / producer | team | title   (open: uc_tools.py blocks <file> ID..., "
            "or Read offset=<line> limit=25)\n" + "\n".join(rows))


def stats(doc):
    size = Path(doc["file"]).stat().st_size // 1024
    kinds = {}
    for b in doc["blocks"]:
        kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
    out = [f"size {size} KB (budget {UC_BUDGET_KB} KB){'  OVER BUDGET' if size > UC_BUDGET_KB else ''}",
           "blocks " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items()))]
    per = {}
    for b in doc["blocks"]:
        if b["kind"] == "SYS":
            e = strip_ticks(b["attrs"].get("ECU", ""))
            per[e] = per.get(e, 0) + 1
    if per:
        out.append(f"SYS per ECU (thin cap {THIN['sys_per_ecu']}, total {THIN['sys_total']}; profile "
                   f"{doc['control'].get('SYS profile', 'none').split()[0] if doc['control'].get('SYS profile') else 'none'}): "
                   + ", ".join(f"{e} {n}{' OVER' if n > THIN['sys_per_ecu'] and e != 'xcom-gateway' else ''}"
                               for e, n in sorted(per.items())))
    long = sorted((len(b["raw"]), b["id"]) for b in doc["blocks"])[-5:]
    out.append("longest blocks: " + ", ".join(f"{i} {n // 1024 or 1} KB" if n > 1024 else f"{i} {n} B" for n, i in reversed(long)))
    return "\n".join(out)


def budget(doc):
    """v0.19.11 (PO improvement 4): the UC stays within its budget. Over budget = size above UC_BUDGET_KB or an ECU
    above the SYS cap (the gateway's routes are exempt). Returns (lines, over). A slim round merges and moves
    detail to the team SWRs; it never drops a requirement's content (no silent descoping)."""
    size = Path(doc["file"]).stat().st_size // 1024
    per = {}
    for b in doc["blocks"]:
        if b["kind"] == "SYS":
            e = strip_ticks(b["attrs"].get("ECU", ""))
            if e != "xcom-gateway":
                per[e] = per.get(e, 0) + 1
    over = []
    if size > UC_BUDGET_KB:
        over.append(f"size {size} KB > {UC_BUDGET_KB} KB")
    over += [f"ECU {e}: {n} SYS > {THIN['sys_per_ecu']}" for e, n in sorted(per.items()) if n > THIN["sys_per_ecu"]]
    lines = [f"UC budget: {'OVER' if over else 'within'} (size {size}/{UC_BUDGET_KB} KB; SYS per ECU cap "
             f"{THIN['sys_per_ecu']}: " + ", ".join(f"{e} {n}" for e, n in sorted(per.items())) + ")"]
    lines += [f"  - {x}" for x in over]
    return lines, bool(over)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["lint", "check", "parse", "roundtrip", "index", "blocks", "stats", "budget"])
    ap.add_argument("file")
    ap.add_argument("ids", nargs="*", help="blocks: the IDs to print (SYS-01 SIG-03 ...)")
    ap.add_argument("--kind", help="index: only blocks of this kind (SYS, SIG, SWR)")
    ap.add_argument("--report")
    ap.add_argument("--out")
    a = ap.parse_args()
    doc = parse(a.file)
    if a.cmd == "index":
        print(index(doc, a.kind))
        return
    if a.cmd == "blocks":
        want = set(a.ids)
        print("\n\n".join(b["raw"].strip() for b in doc["blocks"] if b["id"] in want) or "(no such block)")
        return
    if a.cmd == "stats":
        print(stats(doc))
        return
    if a.cmd == "budget":                       # exit 1 = over budget (A7 slim round, then a PO decision at H1)
        lines, over = budget(doc)
        print("\n".join(lines))
        if a.report:
            Path(a.report).write_text("\n".join(lines) + "\n")
        sys.exit(1 if over else 0)
    if a.cmd == "lint":
        sys.exit(1 if report_lint(doc, lint(doc), a.report) else 0)
    if a.cmd == "check":
        lint(doc)
        sys.exit(1 if report_check(doc, check(doc), a.report) else 0)
    if a.cmd == "parse":
        lint(doc)
        text = yaml.safe_dump(to_yaml(doc), sort_keys=False, allow_unicode=True, width=120)
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(text, encoding="utf-8")
            print(f"wrote {a.out}: {sum(1 for b in doc['blocks'] if b['kind'] in ('SYS', 'SWR'))} requirements, "
                  f"{sum(1 for b in doc['blocks'] if b['kind'] == 'SIG')} signals")
        else:
            print(text)
    if a.cmd == "roundtrip":
        drift = [b["id"] for b in doc["blocks"] if norm(render_block(b)) != norm(b["raw"])]
        if drift:
            print(f"ROUNDTRIP FAIL: {len(drift)} block(s) do not re-render identically: {', '.join(drift)}")
            for b in doc["blocks"]:
                if b["id"] in drift[:3]:
                    print(f"--- source ({b['id']})\n{norm(b['raw'])}\n--- rendered\n{norm(render_block(b))}")
            sys.exit(1)
        print(f"ROUNDTRIP PASS: {len(doc['blocks'])} blocks parse and re-render identically")


if __name__ == "__main__":
    main()
