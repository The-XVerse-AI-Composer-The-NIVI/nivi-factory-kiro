#!/usr/bin/env python3
"""NIVI delivery bundle of a feature (v0.9, design §21.10). Script only: no LLM, no tokens.

  delivery.py build REQ        (re)write <spec folder>/50-delivery/ from the try-out clones
  delivery.py show REQ         one line per patch, in apply order

The PO's one place: ~/xverse-factory/deliveries/<REQ>-<feature> links to the bundle (index: deliveries/README.md).

Layout of 50-delivery/ (one folder per ECU and team, one sub-folder per ASPICE process):

  README.md                      start page: per-team status + team cards, decisions, evidence; the one command
  decisions/                     approvals, change requests (CR) and problem reports (PR)
  teams/<ecu>/<team>/README.md   team card: asked for (SYS parents, SWRs), delivered (branch, patches), tested, review
  deploy.sh                      ./deploy.sh check | apply | status | undo   [--target <X-Verse workspace>]
  manifest.yaml                  repos, base and tested commits, patches in apply order, sha256
  specs/                             every specification, system level first, then the SWE levels:
    SYS.1-stakeholder-needs/         interview log, stakeholder needs, context
    SYS.2-SYS.3-system/              the UC (system requirements + system architecture), diagrams, interface contract
    SWE.1-software-requirements/<ecu>/<team>/   the team's TRS
    SWE.2-software-design/           the SW architecture, packages, and <ecu>/<team>/ designs
  teams/<ecu>/<team>/SWE.3-code/     NN-<repo>.patch: what this team's crew delivered into the integration branch
  teams/<ecu>/<team>/SWE.4-unit-tests/   tests.yaml and results per SWR
  teams/<ecu>/SWE.5-integration/     ECU sign-off, integration fixes (NN-<repo>.patch) and the integration JUnit
  system/SYS.4-SYS.5-verification/   system tests, evidence summary, trace
  .deploy/                           combined/<repo>.patch, files/<repo>.txt, deploy.list (used by deploy.sh)

How the patches are cut: the integration branch nivi/<feature> of each repo is walked first-parent from its fork
point with the base branch. Every commit on that line becomes one patch (diff against its first parent): a B11
merge "integrate <package key>" belongs to that team, a direct commit "<type>(<team>): ..." to that team, anything
else to the ECU's integration. Applied in order, the patches rebuild the tested tree exactly; `build` proves this in
a throw-away clone (manifest `verified: true`) before it writes the bundle.
"""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import results  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

HOME = Path(__file__).resolve().parents[1]
CFG = yaml.safe_load((HOME / "config.yaml").read_text())
SCOPE = re.compile(r"^\w+\(([^)]+)\)")
MERGE = re.compile(r"^integrate (\S+)")


def git(repo, *a, check=True):
    p = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    if check and p.returncode:
        raise RuntimeError(f"git {' '.join(a)} in {repo}: {p.stderr.strip()[-400:]}")
    return p.stdout


def request(req):
    rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text()) or {}
    ws = Path(rs.get("workspace") or "/nonexistent")
    if not (ws / "10-teams" / "packages.yaml").exists():
        sys.exit(f"{req}: no packages.yaml yet (Phase B has not planned the teams)")
    return rs, ws


VNEXT_REPOS = ("xverse-studio", "xverse-platform")


def target_of(repo):
    """v0.26 (P-003): where a repo is deployed, relative to the new X-Verse workspace (manifest `deploy_root`):
    vehicle repos live in its `autoverse` tree, Studio / platform beside it."""
    if repo in ("autoverse-root", "."):
        return "autoverse"
    return repo if repo in VNEXT_REPOS else f"autoverse/{repo}"


def fork_of(clone, tip, base):
    """The commit nivi/<feature> was created from (v0.25.14). The clone's reflog records it exactly
    ("branch: Created from <sha>"); the base branch may exist only as origin/<base> (try-out clones have no local
    copy), not at all (a repo forked from main), or the repo is new (no origin). Fallbacks: <base>, origin/<base>."""
    for ln in git(clone, "reflog", "show", "--format=%H %gs", tip, check=False).splitlines()[::-1]:
        h, _, msg = ln.partition(" ")
        if msg.startswith("branch: Created from"):
            if subprocess.run(["git", "-C", str(clone), "merge-base", "--is-ancestor", h, tip]).returncode == 0:
                return h
            break
    for b in ([] if base in ("", "HEAD") else [base, f"origin/{base}"]):    # HEAD of a clone is its own tip
        if subprocess.run(["git", "-C", str(clone), "rev-parse", "-q", "--verify", f"{b}^{{commit}}"],
                          capture_output=True).returncode == 0:
            return git(clone, "merge-base", b, tip).strip()
    raise RuntimeError(f"{clone}: cannot find where {tip} was forked (no reflog entry, no {base} or origin/{base})")


def slices(clone, feature, base, pk):
    """[(commit, owner, subject)] on the first-parent line base..nivi/<feature>; owner = (ecu, team|None)."""
    tip = f"nivi/{feature}"
    fork = fork_of(clone, tip, base)
    by_key = {p["key"]: p for p in pk}
    by_team = {p["team"].lower(): p for p in pk}
    ecus = sorted({p["ecu"] for p in pk})
    out = []
    for c in git(clone, "rev-list", "--first-parent", "--reverse", f"{fork}..{tip}").split():
        subj = git(clone, "log", "-1", "--format=%s", c).strip()
        m, s = MERGE.match(subj), SCOPE.match(subj)
        p = by_key.get(m.group(1)) if m else by_team.get(s.group(1).lower()) if s else None
        owner = (p["ecu"], p["team"]) if p else (ecus[0] if len(ecus) == 1 else "system", None)
        out.append((c, owner, subj))
    return fork, git(clone, "rev-parse", tip).strip(), out


def verify(clone, fork, tip, patches):
    """Apply the patches in order on a throw-away clone at the fork point; True if the tree equals the tested tip."""
    with tempfile.TemporaryDirectory(prefix="nivi-delivery-") as d:
        t = Path(d) / "c"
        subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", str(clone), str(t)], check=True)
        git(t, "checkout", "-q", fork)
        for f in patches:
            if f.stat().st_size:
                git(t, "apply", "--index", "--whitespace=nowarn", str(f))
        return git(t, "write-tree").strip() == git(clone, "rev-parse", f"{tip}^{{tree}}").strip()


def sha256(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def copy(src, dst):
    if src and Path(src).exists():
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst / Path(src).name)


def build(req):
    rs, ws = request(req)
    feature = rs.get("feature") or ws.parent.parent.name
    root = nivi_paths.TRYOUT / feature
    base = CFG.get("base_branch", "HEAD")
    pk = (yaml.safe_load((ws / "10-teams/packages.yaml").read_text()) or {}).get("packages") or []
    stp = ws / ".phaseb" / "state.yaml"
    st = (yaml.safe_load(stp.read_text()) or {}) if stp.exists() else {}
    out = ws / "50-delivery"
    tmp = ws / ".50-delivery.new"
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / ".deploy" / "combined").mkdir(parents=True)
    (tmp / ".deploy" / "files").mkdir()
    man = {"feature": feature, "request": req, "uc": rs.get("uc"), "base_branch": base,
           "deploy_root": str(nivi_paths.DEPLOY_ROOT),         # v0.26: targets are relative to it
           "built_at": subprocess.run(["date", "-Iseconds"], capture_output=True, text=True).stdout.strip(),
           "h2": (next((a for a in reversed(rs.get("approvals") or []) if a.get("gate") == "H2"), None)
                  if (st.get("steps") or {}).get("H2") == "done" else None),     # only an H2 of this run counts
           "repos": {}}
    deploy_list = []
    for repo in sorted({p["repo"] for p in pk}):
        clone = root / repo
        if not (clone / ".git").exists() or not git(clone, "branch", "--list", f"nivi/{feature}").strip():
            continue
        rp = [p for p in pk if p["repo"] == repo]
        fork, tip, sl = slices(clone, feature, base, rp)
        if not sl:
            continue
        slug = repo.replace("/", "-")
        entries, files = [], []
        for n, (c, (ecu, team), subj) in enumerate(sl, 1):
            d = tmp / "teams" / ecu / (f"{team}/SWE.3-code" if team else "SWE.5-integration")
            d.mkdir(parents=True, exist_ok=True)
            f = d / f"{n:02d}-{slug}.patch"
            f.write_text(git(clone, "diff", "--binary", f"{c}^1", c))
            files.append(f)
            entries.append({"n": n, "file": str(f.relative_to(tmp)), "owner": f"{ecu}/{team or 'integration'}",
                            "commit": c[:12], "subject": subj[:160], "sha256": sha256(f),
                            "empty": f.stat().st_size == 0})
            if f.stat().st_size:
                deploy_list.append(f"{target_of(repo)}\t{slug}\t{f.relative_to(tmp)}")
        comb = tmp / ".deploy" / "combined" / f"{slug}.patch"
        comb.write_text(git(clone, "diff", "--binary", fork, tip))
        touched = git(clone, "diff", "--name-only", fork, tip)
        (tmp / ".deploy" / "files" / f"{slug}.txt").write_text(touched)
        ok = verify(clone, fork, tip, files)
        man["repos"][repo] = {"target": target_of(repo), "clone": str(clone), "fork_point": fork[:12],
                              "tested_tip": tip[:12], "verified": ok, "files_changed": len(touched.split()),
                              "combined": str(comb.relative_to(tmp)), "patches": entries}
        if not ok:
            print(f"WARNING {repo}: the patches do not rebuild nivi/{feature}; deploy.sh will use the combined patch")
    # team and ECU work products
    per = results.per_swr(ws)
    sp = tmp / "specs"
    for f in sorted((ws / "01-stakeholder-needs").glob("*.md")):
        copy(f, sp / "SYS.1-stakeholder-needs")
    for f in [*sorted(ws.glob("UC-*.md")), ws / "10-teams/interface-contract.yaml"]:
        copy(f, sp / "SYS.2-SYS.3-system")
    if (ws / "03-system-architecture").is_dir():
        shutil.copytree(ws / "03-system-architecture", sp / "SYS.2-SYS.3-system" / "03-system-architecture")
    for f in ("10-teams/swe2-architecture.md", "10-teams/packages.yaml"):
        copy(ws / f, sp / "SWE.2-software-design")
    for p in pk:
        td = ws / "10-teams" / p["ecu"] / p["team"]
        dst = tmp / "teams" / p["ecu"] / p["team"]
        copy(ws / p["trs"] if p.get("trs") else None, sp / "SWE.1-software-requirements" / p["ecu"] / p["team"])
        copy(td / "design.md", sp / "SWE.2-software-design" / p["ecu"] / p["team"])
        if (td / "tests.yaml").exists():
            copy(td / "tests.yaml", dst / "SWE.4-unit-tests")
            ids = {t.get("swr") for t in yaml.safe_load((td / "tests.yaml").read_text()) or [] if isinstance(t, dict)}
            lines = [f"{k}: {per[k]['verdict']} · {', '.join(per[k]['tests'])}" for k in sorted(ids - {None}) if k in per]
            (dst / "SWE.4-unit-tests" / "results.txt").write_text(
                f"# Per-SWR results of {p['key']} (results.py, latest integration run first)\n" + "\n".join(lines) + "\n")
        dst.mkdir(parents=True, exist_ok=True)
        (dst / "package.yaml").write_text(yaml.safe_dump(
            {k: p.get(k) for k in ("key", "ecu", "team", "repo", "owned_paths", "in_stage")} |
            {"phase": ((st.get("packages") or {}).get(p["key"]) or {}).get("phase")}, sort_keys=False))
    for ecu in sorted({p["ecu"] for p in pk}):
        so = (st.get("ecu_signoff") or {}).get(ecu)
        d = tmp / "teams" / ecu / "SWE.5-integration"
        d.mkdir(parents=True, exist_ok=True)
        (d / "sign-off.md").write_text(
            f"# ECU sign-off {ecu}\n\n" + (f"- verdict: {'PASS' if so['pass'] else 'FAIL'}\n- run: "
                                           f"`20-ecu-integration/runs/{so['run']}`\n- repo: {so['repo']}\n- at: {so['at']}\n"
                                           if so else "not integrated yet\n"))
        if so:
            copy(ws / "20-ecu-integration/runs" / so["run"] / "results" / "junit.xml", d)
    v = tmp / "system" / "SYS.4-SYS.5-verification"
    for f in ("30-system-verification/system-tests/tests.yaml", "30-system-verification/evidence-summary.md",
              "90-traceability/trace-v2.md"):
        copy(ws / f, v)
    (tmp / ".deploy" / "deploy.list").write_text("\n".join(deploy_list) + "\n")
    (tmp / "manifest.yaml").write_text(yaml.safe_dump(man, sort_keys=False, width=140))
    shutil.copy2(HOME / "templates" / "delivery" / "deploy.sh", tmp / "deploy.sh")
    (tmp / "deploy.sh").chmod(0o755)
    dec = decisions(ws, tmp)
    cards = {}
    for key in dict.fromkeys((p["ecu"], p["team"]) for p in pk):      # one card per team, all its packages
        cards.update(team_card(ws, tmp, [p for p in pk if (p["ecu"], p["team"]) == key], st, man, per, dec))
    (tmp / "README.md").write_text(readme(man, pk, cards, dec, ws))
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    publish_link(req, feature, out)
    return out, man


DELIVERIES = HOME / "deliveries"


def publish_link(req, feature, out):
    """~/xverse-factory/deliveries/<REQ>-<feature> -> the bundle, plus an index of every request (the PO's one place)."""
    DELIVERIES.mkdir(exist_ok=True)
    ln = DELIVERIES / f"{req}-{feature}"
    if ln.is_symlink() or ln.exists():
        ln.unlink()
    ln.symlink_to(out)
    rows = []
    for d in sorted(DELIVERIES.iterdir()):
        if d.is_symlink() and (d / "manifest.yaml").exists():
            m = yaml.safe_load((d / "manifest.yaml").read_text()) or {}
            h2 = m.get("h2")
            rows.append(f"| [{d.name}]({d.name}/README.md) | {m.get('uc')} | {m.get('built_at', '')[:16]} | "
                        + (f"approved H2 ({h2.get('baseline')})" if h2 else "test delivery (not approved)") + " |")
    (DELIVERIES / "README.md").write_text("\n".join([
        "# NIVI deliveries", "", "One folder per request: open its README (start page). Rebuilt by `delivery.py build REQ`.", "",
        "| Request | UC | Built | Status |", "|---|---|---|---|", *rows, ""]))


def decisions(ws, tmp):
    """Copy approvals, change requests and problem reports into decisions/; return [(file, title, deferred keys)]."""
    out = []
    for f in [ws / "approvals.md", *sorted((ws / "changes").glob("*.md")), *sorted((ws / "problems").glob("*.md"))]:
        if not f.exists():
            continue
        copy(f, tmp / "decisions")
        txt = f.read_text()
        title = next((l.lstrip("# ").strip() for l in txt.splitlines() if l.startswith("#")), f.stem)
        deferred = set(re.findall(r"[a-z-]+/sw-xverse-[a-z-]+/[\w-]+/[\w-]+", txt)) if "efer" in txt else set()
        out.append((f.name, title, deferred))
    return out


def pkg_status(p, ps, dec):
    why = next((n for n, _, keys in dec if p["key"] in keys), None)
    return ("built and reviewed" if ps.get("phase") == "done" else
            f"deferred ({why})" if not p.get("in_stage") and why else
            "not in this delivery" if not p.get("in_stage") else f"in progress ({ps.get('phase') or 'not started'})")


def team_card(ws, tmp, pks, st, man, per, dec):
    """teams/<ecu>/<team>/README.md: what the team was asked for, what it delivered, how it was tested (all its packages)."""
    ecu, team = pks[0]["ecu"], pks[0]["team"]
    d = tmp / "teams" / ecu / team
    d.mkdir(parents=True, exist_ok=True)
    rel = lambda f: f"../../../{f}"
    out, lines = {}, [f"# {ecu} / {team}", ""]
    for p in pks:
        ps = (st.get("packages") or {}).get(p["key"]) or {}
        status = out[p["key"]] = pkg_status(p, ps, dec)
        trs = ws / p["trs"] if p.get("trs") else None
        swrs = sorted(set(re.findall(r"^#### (SWR-\d+)", trs.read_text(), re.M))) if trs and trs.exists() else []
        res = [per[k]["verdict"] for k in swrs if k in per]
        rv = ps.get("last_review")
        if rv and Path(rv).exists():
            copy(Path(rv), d / "reviews")
        lines += [f"## Package `{p['key']}`", "", f"**Status:** {status}", "",
                  "| | |", "|---|---|",
                  f"| Repo | `{target_of(p['repo'])}` (branch `{ps.get('branch') or '-'}`) |",
                  f"| Owned paths | {', '.join(f'`{o}`' for o in p.get('owned_paths') or []) or '-'} |",
                  f"| System requirements (parents) | {', '.join(p.get('sys') or []) or '-'} |",
                  f"| Software requirements | {len(swrs)}: {', '.join(swrs[:40])}{' …' if len(swrs) > 40 else ''} |",
                  "| Unit test results | " + (f"{res.count('pass')} pass, {len(res) - res.count('pass')} other, "
                                             f"{len(swrs) - len(res)} without result" if swrs else "-") + " |",
                  f"| Build | tier {ps.get('tier') or '-'}, attempt {ps.get('attempt', '-')}, review round {ps.get('review_round', '-')} |",
                  "", "Read:", "",
                  (f"- SWE.1 requirements (TRS): [{Path(p['trs']).name}]({rel('specs/SWE.1-software-requirements/' + ecu + '/' + team + '/' + Path(p['trs']).name)})"
                   if p.get("trs") else "- SWE.1: -"),
                  f"- SWE.2 design: [design.md]({rel('specs/SWE.2-software-design/' + ecu + '/' + team + '/design.md')})",
                  ("- Code review: [" + Path(rv).name + "](reviews/" + Path(rv).name + ")") if rv and Path(rv).exists() else "- Code review: -",
                  ""]
    pt = [e for r in man["repos"].values() for e in r["patches"] if e["owner"] == f"{ecu}/{team}"]
    lines += ["## Tests and integration", "",
              "- SWE.4 unit tests: [results.txt](SWE.4-unit-tests/results.txt), [tests.yaml](SWE.4-unit-tests/tests.yaml)",
              "- SWE.5 ECU integration: [sign-off](../SWE.5-integration/sign-off.md)", "",
              "## Delivered (SWE.3 code, apply order)", "",
              *([f"- [`{Path(e['file']).name}`](SWE.3-code/{Path(e['file']).name}) · commit `{e['commit']}` · {e['subject']}"
                 for e in pt] or ["- nothing yet"]), ""]
    (d / "README.md").write_text("\n".join(lines))
    return out


def readme(man, pk, cards=None, dec=None, ws=None):
    rows = []
    for repo, r in man["repos"].items():
        for e in r["patches"]:
            rows.append(f"| {e['n']:02d} | `{repo}` | {e['owner']} | `{e['file']}` | {e['subject']} |")
    ver = all(r["verified"] for r in man["repos"].values())
    h2 = man.get("h2")
    return "\n".join([
        f"# Delivery of `{man['feature']}` ({man['request']}, {man['uc']})", "",
        f"Built {man['built_at']} by `delivery.py` (no LLM). "
        + (f"Release candidate approved at H2 by {h2.get('by')} ({h2.get('baseline')})." if h2 else
           "**Not approved at H2 yet:** this is a test delivery."), "",
        "## Start here", "",
        "| ECU | Team | Status | Team card |", "|---|---|---|---|",
        *[f"| {p['ecu']} | {p['team']} | {(cards or {}).get(p['key'], '-')} | "
          f"[README](teams/{p['ecu']}/{p['team']}/README.md) |" for p in pk], "",
        "**Decisions** (`decisions/`): " + (", ".join(f"[{t}](decisions/{n})" for n, t, _ in dec or []) or "none"), "",
        "**Evidence:** [system tests and evidence summary](system/SYS.4-SYS.5-verification/evidence-summary.md) · "
        "[trace](system/SYS.4-SYS.5-verification/trace-v2.md) · the UC: "
        f"[{man['uc']}](specs/SYS.2-SYS.3-system/)", "",
        "## Run it (one command)", "",
        "```bash", "./deploy.sh apply        # applies every patch below to the X-Verse workspace (working tree only, no commit)",
        "```", "",
        "- `./deploy.sh check` dry run: is every target repo there, are the touched files free of your own edits, "
        "do the patches apply?",
        "- `./deploy.sh status` applied or not, per repo.",
        "- `./deploy.sh undo` takes everything out again (reverse order, `git apply -R`).",
        "- `--target <dir>` deploys to another X-Verse workspace instead of the manifest's `deploy_root`.", "",
        "`deploy.sh` never commits, stashes, switches branches or pushes. It stops before touching anything if one of "
        "the touched files has your own uncommitted edits. Each apply is logged in "
        f"`~/xverse-factory/patches/{man['feature']}/APPLIED`, and a copy of exactly what was applied is kept there "
        "for `undo`.", "",
        "After `apply`, build and start X-Verse with your usual tooling (the repo's `make.sh`, then "
        "`python3 run_autoverse.py`); `deploy.sh apply` prints the build hint of each patched repo.", "",
        "## Folders", "",
        "| Folder | ASPICE | Contents |", "|---|---|---|",
        "| `specs/SYS.1-stakeholder-needs/` | SYS.1 | interview log, stakeholder needs |",
        "| `specs/SYS.2-SYS.3-system/` | SYS.2 / SYS.3 | the UC, system architecture diagrams, interface contract |",
        "| `specs/SWE.1-software-requirements/<ecu>/<team>/` | SWE.1 | each team's TRS (software requirements) |",
        "| `specs/SWE.2-software-design/` | SWE.2 | SW architecture, packages, `<ecu>/<team>/` designs |",
        "| `teams/<ecu>/<team>/SWE.3-code/` | SWE.3 | the team's patches, numbered in apply order |",
        "| `teams/<ecu>/<team>/SWE.4-unit-tests/` | SWE.4 | tests.yaml and the result per SWR |",
        "| `teams/<ecu>/SWE.5-integration/` | SWE.5 / SWE.6 | ECU sign-off, integration fixes, integration JUnit |",
        "| `system/SYS.4-SYS.5-verification/` | SYS.4 / SYS.5 | system tests, evidence summary, trace |", "",
        "## Patches in apply order", "",
        ("Proven: applied in this order on the fork point, the patches rebuild the tested try-out branch exactly."
         if ver else "**Warning:** at least one repo's patches did not rebuild its tested branch; `deploy.sh` uses "
                     "that repo's combined patch instead (`.deploy/combined/`)."), "",
        "| # | Repo | Team | File | What |", "|---|---|---|---|---|", *rows, "",
        "## Teams", "",
        "| ECU | Team | Repo | In this delivery |", "|---|---|---|---|",
        *[f"| {p['ecu']} | {p['team']} | `{p['repo']}` | {'yes' if p.get('in_stage') else 'deferred'} |" for p in pk], ""])


def show(req):
    _, ws = request(req)
    m = yaml.safe_load((ws / "50-delivery" / "manifest.yaml").read_text())
    for repo, r in m["repos"].items():
        print(f"{repo} → {m.get('deploy_root', '~/autoverse')}/{r['target']}  fork {r['fork_point']} → tested {r['tested_tip']}  "
              f"verified {r['verified']}")
        for e in r["patches"]:
            print(f"  {e['n']:02d} {e['owner']:<40} {e['file']}{'  (empty)' if e['empty'] else ''}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("build", "show"):
        sp.add_parser(c).add_argument("req")
    a = ap.parse_args()
    if a.cmd == "build":
        out, m = build(a.req)
        n = sum(len(r["patches"]) for r in m["repos"].values())
        print(f"delivery: {out}\n{len(m['repos'])} repo(s), {n} patch(es), verified: "
              f"{all(r['verified'] for r in m['repos'].values())}\nrun: {out}/deploy.sh check   then   {out}/deploy.sh apply")
    else:
        show(a.req)


if __name__ == "__main__":
    main()
