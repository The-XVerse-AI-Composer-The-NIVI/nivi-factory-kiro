#!/usr/bin/env python3
"""NIVI Factory v0.20: the bridge between factory work products and X-Verse vNext XDL (constitution v1.10).

The XDL of the maintainer's Autoverse project (config.yaml vnext.reference_xdl) is the interface contract of the
existing elements. This script never writes into the vNext workspace; it reads it and writes only into --out.

  doctor [--json] [--offline]       what works today: the xdl tool, the reference XDL (plan digest = baseline), the
                                    pinned platform commit, Studio. Picks the verification mode (studio | liverun)
                                    and writes cache/vnext-status.json
  map UC                            UC §11.7 rows and the §4 signals with their XDL route (config vnext.routes)
  scenario UC --out DIR [--deployment NAME]
                                    the §13 nivi-criteria as a Scenario XDL: one observer per mapped key (System
                                    flow), one metric per criterion, traceability `verifies` to its SYS
  deployment UC --name NAME --out DIR
                                    a release candidate as its own Deployment: the reference Deployment with a new
                                    target + artifact for every §11.7 row marked `new deployment`; `satisfies` links
  validate DIR [--json]             xdl validate + experiment compile of the reference set with DIR's Deployment /
                                    Scenario in place of the reference ones; lists the plan sections that differ
  trace UC [--json]                 SYS -> XDL element, criterion -> metric (the A7 trace, XDL side)
  check-catalog [--json]            config vnext.routes / elements vs the System XDL and the signal catalog (CAT-*)

UC check (uc_tools.py check) calls uc_findings(doc): CHK-29..31 on §11.7.
"""
import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import yaml

HOME = Path(__file__).resolve().parents[1]          # the factory clone, wherever it is
API = "xverse.io/xdl/v1alpha1"
NS = "org.xverse.studio.autoverse"
SYSTEM = "autoverse-demo"
TARGET_CLASSES = {"process", "container", "virtual-machine", "emulator", "model-unit", "remote", "physical"}
REALIZATIONS = {"simulated", "virtual", "physical", "hybrid"}
CHANGES = ("none", "new deployment", "new interface", "new component")
REF_CACHE = HOME / "cache" / "vnext" / "reference-xdl"


sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402


def config():
    return yaml.safe_load((HOME / "config.yaml").read_text()) or {}


def cfg():
    """config.yaml vnext with this PC's config.local.yaml vnext on top."""
    return nivi_paths.merged("vnext")


def workspace():
    """$XVERSE_WS, else config vnext.workspace (default ~/xverse-ws). It may not exist: callers check."""
    return nivi_paths._vnext_ws()


def wpath(key, default=""):
    """A vnext path from config, relative to the workspace unless absolute."""
    v = str(cfg().get(key) or default)
    p = Path(os.path.expandvars(v)).expanduser()
    return p if p.is_absolute() else workspace() / p


def catalog_path():
    return nivi_paths.SIGNAL_CATALOG_JSON


def ref_dir():
    """The reference XDL: extracted once from the Studio evidence ZIP into the factory cache (no manual step)."""
    z = wpath("reference_zip")
    if z.is_file() and (not REF_CACHE.is_dir() or z.stat().st_mtime > REF_CACHE.stat().st_mtime):
        tmp = REF_CACHE.with_suffix(".tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                if n.startswith("xdl/") and n.endswith(".xdl.yaml") and ".." not in n:
                    (tmp / Path(n).name).parent.mkdir(parents=True, exist_ok=True)
                    (tmp / Path(n).name).write_bytes(zf.read(n))
        shutil.rmtree(REF_CACHE, ignore_errors=True)
        tmp.rename(REF_CACHE)
    return REF_CACHE


def load_ref():
    """{kind-or-file-stem: resource} of the reference project; None if it is missing."""
    d = ref_dir()
    if not d.is_dir() or not any(d.glob("*.xdl.yaml")):
        return None
    out = {}
    for f in sorted(d.glob("*.xdl.yaml")):
        out[f.name.removesuffix(".xdl.yaml")] = yaml.safe_load(f.read_text())
    return out


def ref(kind, name, element=None):
    r = {"apiVersion": API, "kind": kind, "namespace": NS, "name": name}
    if element:
        r["element"] = element
    return r


def slug(s):
    return re.sub(r"[^a-z0-9-]+", "-", str(s).lower()).strip("-")


def tick(s):
    return str(s or "").strip().strip("`").strip()


# ───────────── UC side

def uc_doc(uc):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import uc_tools
    return uc_tools.parse(uc)


def rows_117(doc):
    """§11.7 rows -> [{element, kind, interfaces, target, target_class, realization, artifact, change, line}]."""
    out = []
    for line, r in doc["tables"].get("11.7", []):
        if len(r) < 7 or r[0] in ("Element", "") or r[0].startswith("<") or tick(r[0]).startswith("<"):
            continue
        tm = re.match(r"`?([^`(\s]+)`?\s*(?:\(([^)]*)\))?", r[3].strip())
        ch = r[6].strip().lower()
        out.append({"element": tick(r[0]), "kind": r[1].strip(), "line": line,
                    "interfaces": re.findall(r"`([a-z0-9][a-z0-9-]*)`", r[2]),
                    "sigs": re.findall(r"SIG-\d+", r[2]),
                    "target": tm.group(1) if tm else "", "target_class": (tm.group(2) or "").strip() if tm else "",
                    "realization": r[4].strip().lower(), "artifact": r[5].strip(),
                    "change": next((c for c in CHANGES if ch.startswith(c)), ch),
                    "deployment": (re.search(r"new deployment\s+`?([a-z0-9-]+)", ch) or [None, None])[1]})
    return out


def element_of_ecu(ecu):
    return (cfg().get("elements") or {}).get(ecu)


def key_routes():
    return {v: k for k, v in (cfg().get("routes") or {}).items()}


def criteria_facts(uc):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import criteria
    return criteria, criteria.uc_facts(uc)


def uc_version(doc):
    v = doc["control"].get("Version", "") or ""
    m = re.search(r"\d+\.\d+(?:\.\d+)?", v)
    return m.group(0) if m else "unknown"


def uc_id(uc):
    m = re.match(r"(UC-\d+)", Path(uc).name)
    return m.group(1) if m else Path(uc).stem


# ───────────── uc_tools check (CHK-29..31)

def uc_findings(doc):
    rows = rows_117(doc)
    if not rows:
        return []
    res = load_ref()
    if res is None:
        return [("warning", "CHK-29", f"§11.7 not checked: reference XDL missing ({ref_dir()}); run xdl_bridge.py doctor")]
    system = res.get("system", {}).get("spec", {})
    elements = {x["id"] for k in ("devices", "componentInstances", "nodes") for x in system.get(k, [])}
    ifaces = {i["id"] for i in system.get("interfaces", [])}
    for r in res.values():
        if r.get("kind") == "Component":
            ifaces |= {i["id"] for i in r["spec"].get("interfaces", [])}
    f = []
    for r in rows:
        where = f"§11.7 line {r['line']} `{r['element']}`"
        if r["element"] not in elements and r["change"] != "new component":
            f.append(("error", "CHK-29", f"{where}: not an element of the System XDL {SYSTEM} "
                                         f"({', '.join(sorted(elements))}); mark it `new component` or fix the name"))
        if r["target_class"] and r["target_class"] not in TARGET_CLASSES:
            f.append(("error", "CHK-30", f"{where}: targetClass '{r['target_class']}' not in {sorted(TARGET_CLASSES)}"))
        if r["realization"] not in REALIZATIONS:
            f.append(("error", "CHK-30", f"{where}: realization '{r['realization']}' not in {sorted(REALIZATIONS)}"))
        if r["change"] not in CHANGES:
            f.append(("error", "CHK-30", f"{where}: XDL change '{r['change']}' not one of {', '.join(CHANGES)}"))
        unknown = [i for i in r["interfaces"] if i not in ifaces]
        if unknown and r["change"] not in ("new interface", "new component"):
            f.append(("error", "CHK-31", f"{where}: interface(s) {', '.join(unknown)} not in the XDL contract; an "
                                         "existing element keeps its interfaces (mark `new interface` if it adds one)"))
        if r["change"] == "new deployment" and not r["deployment"]:
            f.append(("error", "CHK-30", f"{where}: `new deployment` needs a name: new deployment `<name>`"))
    return f


# ───────────── doctor

def run(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def xdl_cmd(*args):
    """`xdl` from the platform checkout; the optional workspace env.sh pins the toolchain, else uv on PATH."""
    import shlex
    env_sh = wpath("env", "env.sh")
    pre = f"source {shlex.quote(str(env_sh))} && " if env_sh.is_file() else ""
    # the venv lives in the factory cache: the factory never writes into the user's workspace (rule 1b)
    venv = HOME / "cache" / "vnext" / "platform-venv"
    inner = "UV_PROJECT_ENVIRONMENT=" + shlex.quote(str(venv)) + " " + shlex.join(
        ["uv", "run", "--frozen", "--project", str(wpath("platform", "xverse-platform")), "xdl", *map(str, args)])
    return run(["bash", "-c", f"{pre}unset VIRTUAL_ENV && {inner}"], timeout=300)


def schema_args():
    out = []
    for s in cfg().get("profile_schemas") or []:
        p = Path(os.path.expandvars(s)).expanduser()
        out += ["--profile-schema", str(p if p.is_absolute() else workspace() / p)]
    return out


def compile_set(files, out_json):
    """-> (validate result, compile result, 'sha256:<hex>' of the plan or None)."""
    v = xdl_cmd("validate", "--format", "json", *schema_args(), *files)
    c = xdl_cmd("experiment", "compile", "--format", "json", *schema_args(), "--output", out_json, *files)
    digest = None
    if c.returncode == 0 and Path(out_json).is_file():
        d = json.loads(Path(out_json).read_text()).get("digest") or {}
        digest = f"{d.get('algorithm', 'sha256')}:{d['value']}" if d.get("value") else None
    return v, c, digest


def doctor(offline=False):
    c, st = cfg(), {"checks": {}}
    plat = wpath("platform", "xverse-platform")
    st["workspace"] = str(workspace())
    st["checks"]["workspace"] = workspace().is_dir()
    st["checks"]["platform_checkout"] = plat.is_dir()
    has_uv = bool(shutil.which("uv")) or wpath("env", "env.sh").is_file()
    ver = xdl_cmd("version") if plat.is_dir() and has_uv else None
    st["missing"] = [str(p) for p in (workspace(), plat, wpath("studio", "xverse-studio"), wpath("reference_zip"))
                     if not p.exists()] + ([] if has_uv else ["uv (not on PATH, no workspace env.sh)"])
    st["checks"]["xdl_tool"] = bool(ver and ver.returncode == 0)
    st["xdl_version"] = ver.stdout.strip() if ver else None
    ref_files = sorted(ref_dir().glob("*.xdl.yaml")) if ref_dir().is_dir() else []
    st["checks"]["reference_xdl"] = len(ref_files) == 8
    if st["checks"]["xdl_tool"] and ref_files:
        with tempfile.TemporaryDirectory() as t:
            v, cc, dg = compile_set(ref_files, Path(t) / "plan.json")
        st["reference_plan"] = dg
        st["checks"]["reference_valid"] = v.returncode == 0
        st["checks"]["reference_plan_matches_baseline"] = st["reference_plan"] == c.get("baseline_plan")
    pin = c.get("pinned_platform", "")
    if offline:
        st["checks"]["pinned_platform_published"] = None
    else:
        probe = HOME / "cache" / "vnext-probe"
        if not (probe / ".git").is_dir():
            run(["git", "init", "-q", probe])
        f = run(["git", "-C", probe, "fetch", "-q", "--depth", "1", "https://github.com/The-Xverse/xverse-platform.git",
                 pin], timeout=120)
        st["checks"]["pinned_platform_published"] = f.returncode == 0
        st["pinned_platform_error"] = None if f.returncode == 0 else (f.stderr.strip().splitlines() or ["?"])[-1]
    studio_py = wpath("studio", "xverse-studio") / ".venv" / "bin" / "python"
    imp = run([studio_py, "-c", "import xverse.maestro.execution, xverse_studio"]) if studio_py.exists() else None
    st["checks"]["studio_installed"] = bool(imp and imp.returncode == 0)
    st["mode"] = "studio" if st["checks"]["studio_installed"] and st["checks"].get("pinned_platform_published") \
        else "liverun"
    st["xdl_checks_available"] = bool(st["checks"]["xdl_tool"] and st["checks"].get("reference_valid"))
    (HOME / "cache").mkdir(exist_ok=True)
    (HOME / "cache" / "vnext-status.json").write_text(json.dumps(st, indent=1))
    return st


def mode():
    """Verification mode from the last doctor run (liverun when unknown)."""
    try:
        return json.loads((HOME / "cache" / "vnext-status.json").read_text()).get("mode", "liverun")
    except (OSError, json.JSONDecodeError):
        return "liverun"


# ───────────── generators

def scenario(uc, deployment=None):
    res = load_ref()
    if res is None:
        raise SystemExit(f"reference XDL missing: {ref_dir()}")
    crit_mod, f = criteria_facts(uc)
    doc = uc_doc(uc)
    base = copy.deepcopy(res["scenario"])
    ifaces = {i["id"]: i for i in res["system"]["spec"]["interfaces"]}
    routes = key_routes()
    name = slug(f"{uc_id(uc)}-criteria")
    observers, metrics, trace, unmapped = {}, [], [], []
    for c in f["criteria"]:
        key = crit_mod.resolve_key(f, c.get("key")) or tick(c.get("key"))
        route = routes.get(key)
        if not route:
            unmapped.append({"criterion": c.get("id"), "key": key})
            continue
        oid = f"obs-{route}"
        it = ifaces.get(route, {})
        observers.setdefault(oid, {
            "id": oid, "targetRef": ref("System", SYSTEM, f"{route}-flow"), "timeDomainId": "host-runtime",
            "samplingIntent": f"Factory criterion observation of Zenoh key {key} (liverun trace or Studio tap); "
                              "host receipt time, source time unmapped.",
            "payloadSchema": it.get("payloadSchema", "urn:xverse:autoverse:wire-utf8-number:v1"),
            "unitSemantics": it.get("unitSemantics", "N/A"),
            "evidenceSinkRef": "urn:xverse:nivi-factory:liverun-trace"})
        mid = slug(f"m-{c.get('id')}")
        metrics.append({"id": mid, "observerIds": [oid],
                        "calculationRef": f"urn:xverse:nivi-factory:criteria:{c.get('check')}:v1",
                        "unitSemantics": it.get("unitSemantics", "N/A"),
                        "acceptance": f"{crit_mod.describe({**c, 'key': key})} (scenario {c.get('scenario')}, "
                                      f"{c.get('req')}; judged by criteria.py)"})
        trace.append({"relation": "verifies", "ref": f"urn:nivi:{uc_id(uc)}:{c.get('req')}",
                      "revision": uc_version(doc), "maturity": "prototype", "elementId": mid})
    if not metrics:
        raise SystemExit("no criterion maps to an XDL route: nothing to export (see `map`)")
    md = base["metadata"]
    md.update(name=name, version=_semver(uc_version(doc)),
              description=f"Pass criteria of {uc_id(uc)} (§13 nivi-criteria), exported by the NIVI Factory")
    md["provenance"] = {"source": f"urn:nivi:{uc_id(uc)}", "revision": uc_version(doc), "maturity": "prototype",
                        "limitations": ["Criteria are judged by the factory (criteria.py) on liverun traces; no "
                                        "Studio evaluator is claimed.",
                                        "Only criteria over keys with an XDL route are exported."]}
    md["traceability"] = trace
    sp = base["spec"]
    if deployment:
        sp["deploymentRef"] = ref("Deployment", deployment)
    sp["observers"], sp["metrics"] = list(observers.values()), metrics
    sp["acceptanceIntent"] = f"Every exported metric meets its acceptance ({uc_id(uc)} §13)."
    ext = base.get("extensions", {}).get("io.xverse.experiment")
    if ext and "target" in ext:
        ext["target"]["name"] = name
    return base, unmapped


def _semver(v):
    p = (re.findall(r"\d+", v) + ["0", "0", "0"])[:3] if v != "unknown" else ["0", "1", "0"]
    return ".".join(str(int(x)) for x in p)


def deployment(uc, name):
    res = load_ref()
    if res is None:
        raise SystemExit(f"reference XDL missing: {ref_dir()}")
    doc = uc_doc(uc)
    rows = [r for r in rows_117(doc) if r["change"] == "new deployment"]
    if not rows:
        raise SystemExit("UC §11.7 has no row with XDL change `new deployment`")
    d = copy.deepcopy(res["deployment"])
    sp = d["spec"]
    targets = {t["id"]: t for t in sp["targets"]}
    trace = []
    sys_by_el = {}
    for b in doc["blocks"]:
        if b["kind"] == "SYS":
            el = element_of_ecu(tick(b["attrs"].get("ECU", "")))
            if el:
                sys_by_el.setdefault(el, []).append(b["id"])
    for r in rows:
        binding = next((b for b in sp["bindings"] if b["logicalRef"].get("element") == r["element"]), None)
        if binding is None:
            raise SystemExit(f"§11.7 `{r['element']}`: no binding in the reference Deployment")
        old = targets[binding["targetId"]]
        tid = r["target"] if r["target"] and not r["target"].startswith("<") else f"{r['element']}-{name}-target"
        sp["targets"].append({**copy.deepcopy(old), "id": tid,
                              "targetClass": r["target_class"] or old["targetClass"]})
        aid = f"{r['element']}-{name}-artifact"
        rev = re.search(r"\b(v?\d+\.\d+(?:\.\d+)?|[0-9a-f]{7,40})\b", re.sub(r"sha256:[0-9a-f]{64}", "", r["artifact"]))
        # v0.25.8: a digest the build pinned (--digest ELEMENT=sha256:...) wins over §11.7 ("pinned at the release")
        dig = re.search(r"sha256:([0-9a-f]{64})", DIGESTS.get(r["element"], "") or r["artifact"])
        sp["artifacts"].append({"id": aid, "artifactKind": "vm-image" if r["target_class"] == "virtual-machine"
                                else "container-image" if (r["target_class"] or old["targetClass"]) == "container"
                                else "build", "version": rev.group(1) if rev else "unknown",
                                **({"digest": f"sha256:{dig.group(1)}"} if dig else {}),
                                "sourceRef": f"urn:nivi:{uc_id(uc)}:{r['element']}", "maturity": "prototype",
                                "limitations": [f"From UC §11.7: {r['artifact'] or 'no artifact named'}; the provider "
                                                "must pin its installation identity before a run."]})
        binding.update(targetId=tid, realizationClass=r["realization"] or binding["realizationClass"],
                       artifactIds=[*binding.get("artifactIds", []), aid])
        for s in sys_by_el.get(r["element"], []):
            trace.append({"relation": "satisfies", "ref": f"urn:nivi:{uc_id(uc)}:{s}", "revision": uc_version(doc),
                          "maturity": "prototype", "elementId": binding["id"]})
    md = d["metadata"]
    md.update(name=name, version=_semver(uc_version(doc)),
              description=f"Release candidate realization of {uc_id(uc)} (NIVI Factory)")
    md["provenance"] = {"source": f"urn:nivi:{uc_id(uc)}", "revision": uc_version(doc), "maturity": "prototype",
                        "limitations": ["A factory release candidate; static XDL only, no Studio admission claimed."]}
    if trace:
        md["traceability"] = trace
    missing = [r["element"] for r in rows if not re.search(r"sha256:[0-9a-f]{64}", DIGESTS.get(r["element"], "") or r["artifact"])]
    if missing:
        print(f"note: no sha256 digest in §11.7 Artifact for {', '.join(missing)}: `validate` will refuse the "
              "Deployment (XDL-BINDING-ARTIFACT-INTEGRITY) until the build pins one", file=sys.stderr)
    return d


DIGESTS = {}   # v0.25.8: element -> sha256:<hex> from --digest


def assemble(out):
    """Reference files with OUT's deployment / scenario in place of the reference ones."""
    files = {f.name: f for f in sorted(ref_dir().glob("*.xdl.yaml"))}
    for f in sorted(Path(out).glob("*.xdl.yaml")):
        kind = (yaml.safe_load(f.read_text()) or {}).get("kind")
        if kind == "Deployment":
            files["deployment.xdl.yaml"] = f
        elif kind == "Scenario":
            files["scenario.xdl.yaml"] = f
        else:
            files[f.name] = f
    return list(files.values())


def validate(out):
    files = assemble(out)
    with tempfile.TemporaryDirectory() as t:
        base_json, new_json = Path(t) / "base.json", Path(t) / "new.json"
        compile_set(sorted(ref_dir().glob("*.xdl.yaml")), base_json)
        v, c, dg = compile_set(files, new_json)
        diff = []
        if base_json.is_file() and new_json.is_file():
            a, b = json.loads(base_json.read_text()), json.loads(new_json.read_text())
            diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    return {"valid": v.returncode == 0, "compiled": c.returncode == 0, "plan": dg,
            "changed_sections": diff, "validate_output": v.stdout[-2000:] + v.stderr[-1000:],
            "files": [str(x) for x in files]}


def trace(uc):
    doc = uc_doc(uc)
    crit_mod, f = criteria_facts(uc)
    routes = key_routes()
    out = {"uc": uc_id(uc), "version": uc_version(doc), "sys": {}, "criteria": {}}
    for b in doc["blocks"]:
        if b["kind"] == "SYS":
            ecu = tick(b["attrs"].get("ECU", ""))
            out["sys"][b["id"]] = {"ecu": ecu, "xdl_element": element_of_ecu(ecu)}
    for c in f["criteria"]:
        key = crit_mod.resolve_key(f, c.get("key")) or tick(c.get("key"))
        out["criteria"][c.get("id")] = {"req": c.get("req"), "key": key, "xdl_route": routes.get(key),
                                        "metric": slug(f"m-{c.get('id')}") if routes.get(key) else None}
    return out


def check_catalog():
    res, c, f = load_ref(), cfg(), []
    if res is None:
        return [("error", "CAT-00", f"reference XDL missing: {ref_dir()}")]
    sysx = res["system"]["spec"]
    flows = {x["id"] for x in sysx["flows"]}
    ifaces = {i["id"]: i for i in sysx["interfaces"]}
    elements = {x["id"] for k in ("devices", "componentInstances") for x in sysx.get(k, [])}
    cp = catalog_path()
    if not cp.is_file():
        f.append(("warning", "CAT-07", f"signal catalog missing ({cp}): key and unit checks skipped"))
    cat = json.loads(cp.read_text()) if cp.is_file() else {"signals": []}
    by_key = {(s.get("zenoh") or {}).get("key"): s for s in cat["signals"] if (s.get("zenoh") or {}).get("key")}
    for route, key in (c.get("routes") or {}).items():
        if f"{route}-flow" not in flows:
            f.append(("error", "CAT-01", f"route {route}: no flow `{route}-flow` in the System XDL"))
        s = by_key.get(key)
        if not s:
            near = [k for k in by_key if k.rsplit("/", 1)[0] == key.rsplit("/", 1)[0]]
            f.append(("warning", "CAT-02", f"route {route}: key {key} is not in the signal catalog"
                                           + (f" (same prefix there: {', '.join(near)})" if near else "")))
            continue
        u_x, u_c = str(ifaces.get(route, {}).get("unitSemantics", "")), str(s.get("unit") or "")
        if u_x and u_c and u_x.lower() != u_c.lower():
            f.append(("warning", "CAT-03", f"route {route} ({key}): unit XDL '{u_x}' vs catalog '{u_c}'"))
    for route in ifaces:
        if route not in (c.get("routes") or {}) and f"{route}-flow" in flows:
            f.append(("info", "CAT-04", f"XDL route {route} has no Zenoh key in config (SOME/IP-only or unmapped)"))
    ecus = (config().get("liverun") or {}).get("ecu_runtime") or {}
    for ecu in ecus:
        el = (c.get("elements") or {}).get(ecu)
        if el and el not in elements:
            f.append(("error", "CAT-05", f"ECU {ecu} maps to element {el}, which the System XDL does not have"))
        elif not el:
            f.append(("info", "CAT-06", f"ECU {ecu} is not an element of the Autoverse System XDL"))
    return f


# ───────────── CLI

def dump(res, path):
    Path(path).write_text(yaml.safe_dump(res, sort_keys=False, allow_unicode=True, width=110))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("doctor"); a.add_argument("--json", action="store_true"); a.add_argument("--offline", action="store_true")
    a = sp.add_parser("map"); a.add_argument("uc")
    a = sp.add_parser("scenario"); a.add_argument("uc"); a.add_argument("--out", required=True); a.add_argument("--deployment")
    a = sp.add_parser("deployment"); a.add_argument("uc"); a.add_argument("--name", required=True); a.add_argument("--out", required=True)
    a.add_argument("--digest", action="append", default=[], metavar="ELEMENT=sha256:HEX",
                   help="v0.25.8: the artifact digest the build pinned for one §11.7 element (release candidate)")
    a = sp.add_parser("validate"); a.add_argument("dir"); a.add_argument("--json", action="store_true")
    a = sp.add_parser("trace"); a.add_argument("uc"); a.add_argument("--json", action="store_true")
    a = sp.add_parser("check-catalog"); a.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.cmd == "doctor":
        st = doctor(a.offline)
        if a.json:
            print(json.dumps(st, indent=1))
        else:
            for k, v in st["checks"].items():
                print(f"{'ok ' if v else '-- ' if v is None else 'NO '} {k}")
            print(f"workspace: {st['workspace']} ($XVERSE_WS or config vnext.workspace)")
            for m in st["missing"]:
                print(f"missing: {m}")
            print(f"mode: {st['mode']}   xdl checks: {'available' if st['xdl_checks_available'] else 'unavailable'}")
        return 0
    if a.cmd == "map":
        doc = uc_doc(a.uc)
        _, f = criteria_facts(a.uc)
        print(json.dumps({"rows_11_7": rows_117(doc), "signals": {k: {**v, "xdl_route": key_routes().get(k)}
                                                                  for k, v in f["signals"].items()}}, indent=1))
        return 0
    if a.cmd == "scenario":
        res, unmapped = scenario(a.uc, a.deployment)
        Path(a.out).mkdir(parents=True, exist_ok=True)
        out = Path(a.out) / f"{res['metadata']['name']}.xdl.yaml"
        dump(res, out)
        print(f"wrote {out}: {len(res['spec']['observers'])} observers, {len(res['spec']['metrics'])} metrics")
        for u in unmapped:
            print(f"  not exported (no XDL route): {u['criterion']} on {u['key']}")
        return 0
    if a.cmd == "deployment":
        for d_ in a.digest:
            el, _, val = d_.partition("=")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", val):
                raise SystemExit(f"--digest {d_}: expected ELEMENT=sha256:<64 hex>")
            DIGESTS[el] = val
        res = deployment(a.uc, slug(a.name))
        Path(a.out).mkdir(parents=True, exist_ok=True)
        out = Path(a.out) / f"{res['metadata']['name']}.xdl.yaml"
        dump(res, out)
        print(f"wrote {out}")
        return 0
    if a.cmd == "validate":
        r = validate(a.dir)
        if a.json:
            print(json.dumps(r, indent=1))
        else:
            print(f"valid: {r['valid']}  compiled: {r['compiled']}  plan: {r['plan']}")
            print(f"plan sections that differ from the reference: {', '.join(r['changed_sections']) or 'none'}")
            if not r["valid"]:
                print(r["validate_output"])
        return 0 if r["valid"] and r["compiled"] else 1
    if a.cmd == "trace":
        print(json.dumps(trace(a.uc), indent=1))
        return 0
    if a.cmd == "check-catalog":
        f = check_catalog()
        if a.json:
            print(json.dumps([{"severity": s, "rule": r, "message": m} for s, r, m in f], indent=1))
        else:
            for s, r, m in f:
                print(f"{s:7} {r}  {m}")
        return 1 if any(s == "error" for s, _, _ in f) else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
