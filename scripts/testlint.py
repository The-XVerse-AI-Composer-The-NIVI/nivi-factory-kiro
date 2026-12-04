#!/usr/bin/env python3
"""NIVI Factory v0.19: static lint of team test code — catches the test defects code reviews kept finding, before
any review session (no LLM, seconds). Rules come from real REQ-001 findings (PR-003, SCORE-COM/LCM reviews).

  testlint.py --clone DIR --files F … [--stage tests|review] [--ecu ECU] [--uc UC] [--json OUT]
  testlint.py --clone DIR --since REV [...]          lint the test files changed since REV

Stages: `tests` (right after the test writer; the implementation may not exist yet, so text the code will print is
not judged) and `review` (after the builder, before the code review session, and at a CHANGE re-entry: every rule).

Rules (error = back to the test writer; warning = shown to the reviewer)
  TL-01 error    a tool the test runs (absolute path / ./name) is not built or installed by anything in the clone
                 (ITC-104b/105: /usr/local/bin/aeb_probe, rc=127 on the bench)
  TL-02 error    [review] runtime log text the test greps for occurs nowhere: not in the clone's sources (outside tests) and not in the
                 ECU's real bench samples — guessed text (PR-003 ITC-101b)
  TL-03 error    the text exists only with different letter case (ITC-152: 0BBB vs the log's 0bbb) — grep -i or
                 the exact case; hex IDs are checked in both stages
  TL-04 warning  asserts a kill exit code (137/143/SIGKILL): the bench restores containers its own way (ITC-155)
  TL-05 warning  captures on-change traffic (sniff / tcpdump / subscribe) and asserts presence, but injects no
                 stimulus first: the verdict depends on bench activity (SCORE-COM review R2, ITC-107b)
  TL-06 error    a Zenoh key that is neither in the signal catalog nor in the UC §4 (invented interface)
  TL-07 warning  fixed sleep ≥ 3 s with no polling loop (slow and flaky; poll with a deadline)
  TL-08 warning  stops / kills / restarts a container: runs only with `ecu-bench --lifecycle` (PO OK) and never while
                 run_autoverse.py supervises the stack (the live stack's supervisor
                 would shut the whole X-Verse down: incident 2026-11-10 11:37)
  TL-09 error    (v0.23.12) wiring test missing: the package harness declares `entry_points` (the real way a user
                 reaches the feature: a Studio card, a service start, an ECU start script) and tests.yaml has no test
                 with `wiring: <entry id>` for one of them, or that test's name is not in its file. Unit tests can be
                 green while new code is never called (REQ-002 XV-STUDIO review 1: library code, card unchanged).
Suppress one finding on its line with `# testlint: ok TL-nn <reason>` (the reviewer sees the reason).
Exit: 0 no errors, 1 errors."""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
CATALOG = nivi_paths.SIGNAL_CATALOG_JSON
SAMPLES = HOME / "cache" / "bench-samples"
SRC_EXT = (".c", ".cc", ".cpp", ".h", ".hpp", ".rs", ".py", ".kt", ".java", ".sh", ".json", ".yaml", ".yml", ".toml",
           ".conf", ".cfg", ".bazel", ".bzl", ".txt", ".in", ".service", ".env", "Dockerfile", "BUILD", "Makefile")
TEST_PART = re.compile(r"(^|/)(tests?|testing|itc|integration_tests?)(/|$)", re.I)
KEY_RE = re.compile(r"""["'`]((?:vehicle|adas|vcu|body|cluster|hmi|chassis|powertrain|diag|xverse|carla|ivi|bcm|ota)"""
                    r"""(?:/[A-Za-z0-9_\-*]+){1,6})["'`]""")
GREP_RE = re.compile(r"""\bgrep\b(?P<flags>(?:\s+-[A-Za-z]+)*)\s+(?:-e\s+)?(?P<q>["'])(?P<pat>.+?)(?P=q)(?P<rest>[^|;&]*)""")
RUNTIME_RE = re.compile(r"(\blogs\b|\$\{?\w*(LOG|log|OUT|out)\w*|journalctl|stdout|stderr|logcat|xvbench\.py\s+logs|"
                        r"adas_exec|\bfirst_ts\b|sniff)")
PATVAR_RE = re.compile(r"""^\s*(?:export\s+)?(?P<var>RE_\w+|\w+_RE|PAT\w*|\w+_PATTERN)=["']?(?:\$\{\w+:-)?(?P<pat>[^"'}]+)""")
HEX_RE = re.compile(r"\b(?:0x)?([0-9A-Fa-f]{4})\b")
PYLOG_RE = re.compile(r"""(?P<q>["'])(?P<pat>[^"'\n]{6,})(?P=q)\s+(?:not\s+)?in\s+\w*(log|out|stdout|stderr|text|lines)\w*""", re.I)
PYRE_RE = re.compile(r"""re\.(?:search|match|findall)\(\s*r?(?P<q>["'])(?P<pat>.+?)(?P=q)\s*,\s*\w*(log|out|stdout|text|line)""", re.I)
TOOL_RE = re.compile(r"""(?:^|[\s;|&(`'"=])(?P<tool>/usr/(?:local/)?bin/[A-Za-z0-9_.\-]+|/opt/[A-Za-z0-9_./\-]+|\./[A-Za-z0-9_\-]+)""")
SYSTEM_TOOLS = {"bash", "sh", "env", "python3", "python", "timeout", "grep", "awk", "sed", "jq", "tcpdump", "nc",
                "docker", "curl", "cat", "test", "sleep", "date", "ip", "ss", "ps", "kill", "pgrep", "true", "false"}
CAPTURE_RE = re.compile(r"\b(sniff|tcpdump|tshark|declare_subscriber|z_sub|subscribe)\b")
STIM_RE = re.compile(r"\b(put|publish|declare_publisher|z_put|inject|stim|send_event|xvbench\.py\s+put|carla_stim)\b")
KILLCODE_RE = re.compile(r"(\b13[7]\b|\b143\b|SIGKILL|-9\b)")
SLEEP_RE = re.compile(r"\b(?:time\.)?sleep\s*\(?\s*(\d+(?:\.\d+)?)")
LOOP_RE = re.compile(r"\b(while|for|until|deadline|retry|poll)\b")
INVASIVE_RE = re.compile(r"(docker\s+(stop|kill|restart|rm)\b|\$COMPOSE\s+(stop|kill|restart|rm|run|pause)\b|"
                         r"adas_exec\s+kill\b)")
OK_RE = re.compile(r"testlint:\s*ok\s+(TL-\d+)")


def sh(*cmd, cwd=None):
    return subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)


def literal(pat):
    """Longest fixed fragment of a grep / regex pattern (≥ 5 chars), or None for pure regex."""
    pat = re.sub(r"\$\{[^}]*\}|\$\w+|%\w|\{\}", "\x00", pat)         # shell / printf variables are not text
    p = re.sub(r"\\[sdwSDWbB]|\\.|\[[^\]]*\]|\(\?[^)]*\)|[.*+?{}()|^$]", "\x00", pat)
    frags = [f.strip() for f in p.split("\x00") if len(f.strip()) >= 5]
    return max(frags, key=len) if frags else None


class Corpus:
    """Text the system can really emit: the clone's non-test sources + the ECU's real bench samples."""

    def __init__(self, clone, ecu=None, rev=None):
        self.clone = Path(clone)
        self.src, self.all_names = [], set()
        if rev:                               # sources of another branch, without a checkout
            files = sh("git", "-C", str(clone), "ls-tree", "-r", "--name-only", rev, "--", ".", cwd=clone).stdout.splitlines()
            want = [f for f in files if not TEST_PART.search(f) and f.endswith(SRC_EXT)]
            self.all_names = {Path(f).name for f in files}
            if want:
                p = subprocess.run(["git", "-C", str(clone), "cat-file", "--batch"], input="".join(
                    f"{rev}:./{f}\n" for f in want), capture_output=True, text=True, errors="replace", cwd=clone)
                self.src.append(p.stdout)
        else:
            files = sh("git", "-C", str(clone), "ls-files", cwd=clone).stdout.splitlines()
            for f in files:
                self.all_names.add(Path(f).name)
                if TEST_PART.search(f) or not f.endswith(SRC_EXT):
                    continue
                p = self.clone / f
                try:
                    if p.stat().st_size < 2_000_000:
                        self.src.append(p.read_text(errors="replace"))
                except OSError:
                    pass
        self.samples = ""
        for s in ([SAMPLES / f"{ecu}.md"] if ecu else list(SAMPLES.glob("*.md"))):
            if s.exists():
                self.samples += s.read_text(errors="replace")
        self.text = "\n".join(self.src) + "\n" + self.samples
        self.low = self.text.lower()

    def tool_known(self, name):
        n = Path(name).name
        return n in SYSTEM_TOOLS or any(re.search(rf"(?<![A-Za-z0-9_\-]){re.escape(n)}(?![A-Za-z0-9_\-])", t)
                                        for t in self.src)


def catalog_keys():
    try:
        cat = json.loads(CATALOG.read_text())
        return {s.get("zenoh", {}).get("key") for s in cat.get("signals", []) if s.get("zenoh", {}).get("key")}
    except Exception:  # noqa: BLE001
        return set()


def uc_keys(uc):
    if not uc:
        return set()
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import criteria
        return set(criteria.uc_facts(uc)["signals"])
    except Exception:  # noqa: BLE001
        return set()


def key_ok(k, known):
    if k in known:
        return True
    if "*" in k:
        rx = re.compile("^" + re.escape(k).replace(r"\*\*", ".*").replace(r"\*", "[^/]+") + "$")
        return any(rx.match(x) for x in known)
    return False


def case_check(pat, corpus, icase):
    """TL-03 for hex service / event IDs: the vsomeip log prints them lowercase (0bbb), tests often write 0BBB."""
    if icase:
        return None
    for h in HEX_RE.findall(pat):
        rx = rf"(?<![0-9A-Za-z])(?:0x)?{h}(?![0-9A-Za-z])"
        if not re.search(r"[A-Fa-f]", h) or re.search(rx, corpus.samples):
            continue
        if re.search(rx, corpus.samples, re.I):
            return h
    return None


def lint_file(path, rel, corpus, keys, lifecycle=False, stage="review"):
    out = []
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return out
    text = "\n".join(lines)
    # the helper that applies a pattern variable usually lives next to the test (itc_lib.sh / itc_lib.py)
    near = text + "".join(x.read_text(errors="replace") for x in Path(path).parent.glob("*lib*")
                          if x.is_file() and x != Path(path))
    icase_lib = bool(re.search(r"grep\s+-\w*i|re\.I\b|IGNORECASE", near))

    def add(sev, rule, ln, msg):
        if OK_RE.search(lines[ln - 1] if 0 < ln <= len(lines) else "") and rule in lines[ln - 1]:
            return
        out.append({"severity": sev, "rule": rule, "file": rel, "line": ln, "message": msg})

    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if s.startswith(("#", "//")) and "testlint" not in s:
            continue
        for m in TOOL_RE.finditer(ln):
            t = m.group("tool")
            if not corpus.tool_known(t):
                add("error", "TL-01", i, f"runs `{t}`, but nothing in the clone builds or installs `{Path(t).name}` "
                                         "(build it under the owned paths and install it in the image, or drop the step)")
        pats = []
        for m in GREP_RE.finditer(ln):
            rest = (m.group("rest") or "").split()
            if rest and not rest[0].startswith("-") and not RUNTIME_RE.search(" ".join(rest)):
                continue                      # grep on a file of the repo, not on runtime output
            if not RUNTIME_RE.search(ln) and "container/" not in rel:
                continue
            pats.append((m.group("pat"), bool(re.search(r"-\w*i", m.group("flags") or ""))))
        pats += [(m.group("pat"), False) for m in PYLOG_RE.finditer(ln)]
        pats += [(m.group("pat"), "re.I" in ln or "IGNORECASE" in ln) for m in PYRE_RE.finditer(ln)]
        pv = PATVAR_RE.search(ln)
        if pv:                                # pattern kept in a variable (ITC-152: RE_STATUS=0x0BBB|0BBB)
            pats.append((pv.group("pat"), icase_lib))
        for pat, icase in pats:
            h = case_check(pat, corpus, icase)
            if h:
                add("error", "TL-03", i, f"`{h}` appears in the real output only in another letter case "
                                         f"({h.lower()}): use grep -i / re.I or the exact case")
                continue
            if stage != "review" or KEY_RE.search(f'"{pat}"') or re.fullmatch(r"[0-9a-fA-Fx:. |]+", pat):
                continue
            lit = literal(pat)
            if not lit or "$" in lit:
                continue
            if lit in corpus.text:
                continue
            if lit.lower() in corpus.low:
                if not icase:
                    add("error", "TL-03", i, f"`{lit}` exists only with different letter case in the real output "
                                             "(use the exact case or grep -i)")
                continue
            add("error", "TL-02", i, f"`{lit}` occurs nowhere in the ECU's sources or real bench samples: guessed "
                                     "text (take it from `xvbench.py samples <ECU>` / the sniffer)")
        for m in KEY_RE.finditer(ln):
            k = m.group(1)
            if keys and not key_ok(k, keys):
                add("error", "TL-06", i, f"Zenoh key `{k}` is not in the signal catalog or the UC §4 (invented interface)")
        if re.search(r"(==|-eq|!=|-ne|assert|exit_code|returncode|\$\?)", ln) and KILLCODE_RE.search(ln):
            add("warning", "TL-04", i, "asserts a kill exit code: the bench restores containers its own way; check "
                                       "the clean-shutdown log line / state instead")
        sm = SLEEP_RE.search(ln)
        if sm and float(sm.group(1)) >= 3 and not LOOP_RE.search("\n".join(lines[max(0, i - 4):i + 2])):
            add("warning", "TL-07", i, f"fixed sleep {sm.group(1)} s without polling: poll with a deadline instead")
        if INVASIVE_RE.search(ln):
            add("warning", "TL-08", i, "stops / kills / restarts a container: a lifecycle test (runs only with "
                                       "`ecu-bench --lifecycle`, never while run_autoverse.py supervises the stack); "
                                       "prefer a throw-away harness container for lifecycle checks")
    if CAPTURE_RE.search(text) and not STIM_RE.search(text) and re.search(
            r"(count|len\(|-ge\s*1|>=\s*1|>\s*0|-gt\s*0|at least|\bany\()", text):
        ln = next((i for i, x in enumerate(lines, 1) if CAPTURE_RE.search(x)), 1)
        add("warning", "TL-05", ln, "captures on-change traffic and asserts presence, but injects no stimulus first: "
                                    "the verdict depends on bench activity (put an input change, then expect the event)")
    return out


def changed_tests(clone, since, test_paths=()):
    fs = sh("git", "-C", str(clone), "diff", "--name-only", f"{since}..HEAD").stdout.splitlines()
    fs += sh("git", "-C", str(clone), "diff", "--name-only").stdout.splitlines()
    fs += sh("git", "-C", str(clone), "ls-files", "--others", "--exclude-standard").stdout.splitlines()
    return sorted({f for f in fs if (TEST_PART.search(f) or any(f.startswith(t) for t in test_paths))
                   and (Path(clone) / f).is_file()})


def run(clone, files, ecu=None, uc=None, stage="review", rev=None):
    corpus = Corpus(clone, ecu, rev)
    keys = catalog_keys() | uc_keys(uc)
    out = []
    for f in files:
        p = Path(f) if Path(f).is_absolute() else Path(clone) / f
        rel = str(p.relative_to(clone)) if str(p).startswith(str(clone)) else str(f)
        lifecycle = "lifecycle" in rel.lower() or "lifecycle" in (p.read_text(errors="replace")[:600].lower()
                                                                   if p.exists() else "")
        out += lint_file(p, rel, corpus, keys, lifecycle, stage)
    return out


def wiring_check(clone, tests_yaml, entry_points):
    """TL-09: every declared entry point has at least one wiring test in tests.yaml that exists in its file."""
    import yaml
    eps = [(e.get("id") if isinstance(e, dict) else str(e)) for e in (entry_points or [])]
    eps = [e for e in eps if e]
    if not eps:
        return []
    try:
        tests = yaml.safe_load(Path(tests_yaml).read_text()) or []
    except Exception:  # noqa: BLE001
        tests = []
    out = []
    for e in eps:
        ts = [t for t in tests if isinstance(t, dict) and str(t.get("wiring", "")) == e]
        ok = [t for t in ts if t.get("file") and (Path(clone) / t["file"]).is_file()
              and str(t.get("name", "")) in (Path(clone) / t["file"]).read_text(errors="replace")]
        if not ok:
            out.append({"rule": "TL-09", "severity": "error", "file": str(tests_yaml), "line": 1,
                        "message": f"no wiring test for entry point `{e}`: add a test that starts the feature through "
                                   f"`{e}` itself (not the new library code directly) and asserts the new path is taken; "
                                   f"list it in tests.yaml with `wiring: {e}`" + (" (the listed one is not in its file)" if ts else "")})
    return out


def report(findings):
    lines = [f"{x['severity'].upper():<7} {x['rule']} {x['file']}:{x['line']} {x['message']}" for x in findings]
    e = sum(1 for x in findings if x["severity"] == "error")
    lines.append(f"TESTLINT {'PASS' if not e else 'FAIL'}: {e} errors, {len(findings) - e} warnings")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clone", required=True)
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--since")
    ap.add_argument("--test-paths", nargs="*", default=[])
    ap.add_argument("--stage", choices=["tests", "review"], default="review")
    ap.add_argument("--rev", help="judge against the sources of this branch / commit (default: the checkout)")
    ap.add_argument("--ecu")
    ap.add_argument("--uc")
    ap.add_argument("--json")
    ap.add_argument("--tests-yaml", help="v0.23.12: the package tests.yaml (TL-09 wiring tests)")
    ap.add_argument("--harness", help="v0.23.12: the package harness.yaml (its entry_points)")
    a = ap.parse_args()
    files = a.files or (changed_tests(a.clone, a.since, a.test_paths) if a.since else [])
    wf = []
    if a.tests_yaml and a.harness:
        import yaml
        try:
            eps = (yaml.safe_load(Path(a.harness).read_text()) or {}).get("entry_points") or []
        except Exception:  # noqa: BLE001
            eps = []
        wf = wiring_check(a.clone, a.tests_yaml, eps)
    if not files and not wf:
        print("TESTLINT PASS: no test files to lint")
        return
    f = (run(a.clone, files, a.ecu, a.uc, a.stage, a.rev) if files else []) + wf
    print(report(f))
    if a.json:
        Path(a.json).write_text(json.dumps(f, indent=1))
    sys.exit(1 if any(x["severity"] == "error" for x in f) else 0)


if __name__ == "__main__":
    main()
