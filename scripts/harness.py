#!/usr/bin/env python3
"""NIVI Factory harness: build, test and statically analyse a try-out clone in Docker (design §8.1, §8.5).

Images are always tagged xverse-tryout/<feature>/<image>:<tag>. Tests run with --network none.
Nothing here ever touches ~/autoverse, a deployed image tag or a registry.

  build  --feature F --clone DIR --harness H.yaml --tag T [--log FILE]
  test   --feature F --harness H.yaml --tag T --out DIR
  check  --feature F --clone DIR --harness H.yaml [--tag T] [--out DIR]   build + test the working tree (tag dev-*)
  sa     --feature F --clone DIR --harness H.yaml --base REV --out DIR   static analysis, new findings only
  qnx    --feature F --clone DIR --harness H.yaml [--out DIR]   the harness's qnx_build / qnx_boot (v0.25, qnx_check.py)
  find-harness REPO [--extra DIR]                                   print the harness file for a repo

Exit code 0 = pass, 1 = fail, 2 = usage / environment error.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import xml.etree.ElementTree as ET
import time
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
AUTOVERSE = nivi_paths.AUTOVERSE
os.environ.setdefault("NIVI_HOME", str(HOME))    # v0.20: harness files may say ${NIVI_HOME}/harness/... (portable)


def die(msg, code=2):
    print(msg, file=sys.stderr)
    sys.exit(code)


SLOT_DIR = Path.home() / ".cache" / "nivi"


def is_heavy(h, cmd, quick=False):
    """v0.23.23 (PO 2026-11-12): a heavy harness (`heavy: true`: Studio's ~1600 tests, S-CORE Bazel / CodeQL) runs
    its Phase B check / test (B1 baseline runs: measured under the same conditions as the checks, never beside
    another heavy run, v0.24.1) / integrate / sa / quality alone on the machine; an agent's quick check never waits."""
    lim = __import__("nivi_paths").merged("limits") or {}
    heavy = bool(h.get("heavy") or h.get("qnx_build") or h.get("qnx_boot"))     # v0.25: QNX builds/boots are heavy
    return heavy and lim.get("heavy_slot", True) and cmd in ("check", "test", "integrate", "sa", "quality", "qnx") \
        and not quick


class heavy_slot:
    """Host-wide slot (flock, released by the kernel if the holder dies): one heavy run at a time. The holder is in
    heavy-slot.json, every waiter in heavy-wait/<pid>.json (the board shows them)."""

    def __init__(self, what):
        self.what = what

    def __enter__(self):
        SLOT_DIR.mkdir(parents=True, exist_ok=True)
        self.f = open(SLOT_DIR / "heavy-slot.lock", "w")
        me = {"pid": os.getpid(), "what": self.what, "since": time.time()}
        wf = SLOT_DIR / "heavy-wait" / f"{os.getpid()}.json"
        t0, said = time.time(), 0
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not said or time.time() - said > 300:
                    try:
                        held = json.loads((SLOT_DIR / "heavy-slot.json").read_text())
                    except (OSError, ValueError):
                        held = {}
                    print(f"waiting for the heavy test slot ({int(time.time() - t0) // 60} min; held by "
                          f"{held.get('what', '?')} since {int((time.time() - held.get('since', time.time())) // 60)} min)",
                          flush=True)
                    wf.parent.mkdir(exist_ok=True)
                    wf.write_text(json.dumps({**me, "since": t0, "held_by": held.get("what")}))
                    said = time.time()
                time.sleep(5)
        wf.unlink(missing_ok=True)
        if time.time() - t0 > 5:
            print(f"heavy test slot acquired after {int(time.time() - t0) // 60} min", flush=True)
        (SLOT_DIR / "heavy-slot.json").write_text(json.dumps(me))
        return self

    def __exit__(self, *a):
        (SLOT_DIR / "heavy-slot.json").unlink(missing_ok=True)
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def load(h):
    return yaml.safe_load(Path(h).read_text())


def cpus_of(h):
    """CPU share of the harness's containers (harness `run.cpus`, else config limits.harness_cpus); v0.23.23: Bazel's
    jobs follow it (--local_cpu_resources), it saw all 16 cores inside an 8-CPU container."""
    import nivi_paths
    return (h.get("run") or {}).get("cpus") or (nivi_paths.merged("limits") or {}).get("harness_cpus")


def run_extras(h):
    """v0.22: container options for toolchains that live outside the image (harness `run:`): `devices` (e.g. /dev/kvm)
    and `mounts` ("host:target[:ro]"). Host paths may use ${KEY} for the machine paths in config.yaml `machine:`
    (each computer sets its own in config.local.yaml, e.g. QNX_SDP, QNX_LICENSE); a missing path is an environment
    error, never silently skipped."""
    spec = h.get("run") or {}
    import nivi_paths
    # v0.23.20: CPU share per test container (harness `run.cpus`, else config limits.harness_cpus): one package's
    # Bazel / CodeQL build used every core while Studio's timing-sensitive tests ran next to it (load 32 on 16 cores)
    cpus = cpus_of(h)
    out = ["--cpus", str(cpus)] if cpus else []
    if not spec:
        return out
    env = {k.upper(): str(Path(os.path.expanduser(str(v)))) for k, v in (nivi_paths.merged("machine") or {}).items()}
    for d in spec.get("devices") or []:
        if not Path(d).exists():
            die(f"harness device {d} missing on this machine")
        out += ["--device", d]
    for m in spec.get("mounts") or []:
        parts = str(m).split(":")
        host = re.sub(r"\$\{(\w+)\}", lambda x: env.get(x.group(1), "${" + x.group(1) + "}"), parts[0])
        if "${" in host or not Path(os.path.expanduser(host)).exists():
            die(f"harness mount {m}: host path {host} missing; set it in config.local.yaml `machine:`")
        out += ["-v", ":".join([str(Path(os.path.expanduser(host))), *parts[1:]])]
    return out


def image(feature, h, tag):
    return f"xverse-tryout/{feature}/{h['image']}:{tag}"


def safe_clone(clone):
    c = Path(clone).expanduser().resolve()
    if c == AUTOVERSE or AUTOVERSE in c.parents:
        die(f"refusing: {c} is inside ~/autoverse (golden rule)")
    return c


NET_RETRIES = 2
NET_FAIL = re.compile(r"timed? ?out|Temporary failure in name resolution|Could not resolve host|Connection (reset|refused)|"
                      r"TLS handshake timeout|Error downloading|Failed to fetch|curl: \(\d+\)|503 Service Unavailable", re.I)


NOSPACE = re.compile(r"no space left on device|ENOSPC|not enough (free )?(disk )?space", re.I)


def diskguard_target():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import diskguard
    return diskguard.cfg()["target"]


def disk_ok(need=None):
    """v0.13: before a docker build / run, free disk the factory owns if space is low (diskguard.py); exit 5 with
    DISK-FULL when even the cleanup cannot free enough, so phaseb pauses the run instead of failing an attempt."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import diskguard
    ok, rep = diskguard.ensure(need, out=lambda m: print(f"[disk] {m}", file=sys.stderr))
    if not ok:
        die(f"DISK-FULL: the disk is still too full after the factory cleanup.\n{rep}\n"
            "Free some space (see ~/xverse-factory/journal/disk-cleanup.log), then resume.", 5)


def _gb(size):
    m = re.match(r"([\d.]+)\s*([kMGT]?B)", size or "")
    return float(m.group(1)) * {"B": 1e-9, "kB": 1e-6, "MB": 1e-3, "GB": 1, "TB": 1e3}[m.group(2)] if m else 0.0


SIZES = Path(__file__).resolve().parents[1] / "cache" / "image-sizes.json"   # v0.19.2: largest build per harness


def record_size(img):
    repo = img.rpartition(":")[0]
    b = subprocess.run(["docker", "image", "inspect", img, "--format", "{{.Size}}"], capture_output=True, text=True).stdout
    if b.strip().isdigit():
        try:
            d = json.loads(SIZES.read_text()) if SIZES.exists() else {}
            d[repo] = round(max(d.get(repo, 0), int(b) / 1e9), 1)
            SIZES.parent.mkdir(parents=True, exist_ok=True)
            SIZES.write_text(json.dumps(d, indent=1))
        except OSError:
            pass


def build_need(img):
    """v0.19.2: a build needs about as much as the largest earlier image of the same harness (the S-CORE integration
    image is ~24 GB), plus a margin. Older commit images of that harness (not base-*, not used by a container) are
    superseded by this build: they are removed first when the disk is short."""
    repo, _, tag = img.rpartition(":")
    rows = subprocess.run(["docker", "image", "ls", repo, "--format", "{{.Tag}}\t{{.Size}}"],
                          capture_output=True, text=True).stdout.split("\n")
    imgs = [r.split("\t") for r in rows if "\t" in r]
    seen = json.loads(SIZES.read_text()).get(repo, 0) if SIZES.exists() else 0
    need = max([_gb(s) for _, s in imgs] + [seen]) + 3
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import diskguard
    if diskguard.free_gb(diskguard.cfg()["path"]) < max(need, diskguard.cfg()["hard"]):
        diskguard.remove_superseded(repo, tag, out=lambda m: print(f"[disk] {m}", file=sys.stderr))
    return need


def run(cmd, log=None, **kw):
    docker = cmd[:1] == ["docker"] and cmd[1:2] in (["build"], ["run"])
    if docker:
        need = None
        if cmd[1] == "build" and "-t" in cmd:
            need = build_need(cmd[cmd.index("-t") + 1])
        disk_ok(need)
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if docker and p.returncode and NOSPACE.search(p.stdout + p.stderr):
        disk_ok(need=diskguard_target())          # the build itself filled the disk: clean up and retry once
        p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if docker and cmd[1] == "build" and "-t" in cmd and p.returncode == 0:
        record_size(cmd[cmd.index("-t") + 1])
    if log:
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        Path(log).write_text(f"$ {' '.join(cmd)}\n{p.stdout}\n{p.stderr}")
    return p


def exists(img, tag):
    """v0.19.3 PO rule: check before creating anything heavy. A commit-tagged image (not dev*) is immutable for that
    commit: reuse it instead of building it again."""
    if tag.startswith("dev") or run(["docker", "image", "inspect", img]).returncode:
        return False
    print(f"reuse {img}: already built for this commit")
    return True


def build(feature, clone, h, tag, log=None):
    c = safe_clone(clone)
    img = image(feature, h, tag)
    if exists(img, tag):
        return 0
    for n in range(1, NET_RETRIES + 2):
        p = run(["docker", "build", "-t", img, "-f", str(c / os.path.expandvars(h["build"]["dockerfile"])),
                 str(c / h["build"]["context"])],
                log=log)
        if p.returncode == 0 or n > NET_RETRIES or not NET_FAIL.search(p.stdout + p.stderr):
            break
        # a download blip is not the agent's problem: retry here instead of spending an LLM attempt on it
        print(f"build {img}: network failure, retry {n}/{NET_RETRIES} in {30 * n} s")
        time.sleep(30 * n)
    print(f"build {img}: {'ok' if p.returncode == 0 else 'FAILED'}")
    if p.returncode:
        print("\n".join((p.stdout + p.stderr).splitlines()[-40:]))
    return p.returncode


def quick_cmd(h):
    """v0.23.12 (two test levels): the harness's quick test command, or None. `quick.cmd` runs the package's own tests
    plus the existing tests of the modules it touches (minutes); the agents run it. Phase B's own checks (C3 red check,
    C4) always run the full `test.cmd`, so the gate is unchanged."""
    q = h.get("quick")
    return (q.get("cmd") if isinstance(q, dict) else q) or None


def test(feature, h, tag, out, quick=False):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    uid = f"{os.getuid()}:{os.getgid()}"
    qc = quick_cmd(h) if quick else None
    if quick:
        print("test level: QUICK (package tests + touched modules; Phase B runs the full suite after your session)"
              if qc else "test level: FULL (this harness declares no quick level)")
    cmd = f"{qc or h['test']['cmd']}; rc=$?; chown -R {uid} /out; exit $rc"
    p = run(["docker", "run", "--rm", "--network", "none", *run_extras(h), "-v", f"{out}:/out", image(feature, h, tag), "sh", "-c", cmd],
            log=out / "test.log")
    summary = junit_summary(out / "junit.xml")
    (out / "summary.json").write_text(json.dumps({"exit": p.returncode, **summary}, indent=1))
    print(f"test {image(feature, h, tag)}: {'PASS' if p.returncode == 0 else 'FAIL'} {summary}")
    if p.returncode:
        print(digest(out, p.stdout + p.stderr))
    return 0 if p.returncode == 0 else 1


# ───────────── fast check (design §21.5): base image + persistent build cache volume, no per-check image

def base_image(feature, c, h, log):
    ck = h["check"]
    df = Path(os.path.expandvars(ck["dockerfile"])).expanduser()
    tag = "base-" + hashlib.sha256(df.read_bytes()).hexdigest()[:10]
    img = image(feature, h, tag)
    if run(["docker", "image", "inspect", img]).returncode == 0:
        return img, 0
    for n in range(1, NET_RETRIES + 2):
        p = run(["docker", "build", "-t", img, "-f", str(df), str(c / ck["context"])], log=log)
        if p.returncode == 0 or n > NET_RETRIES or not NET_FAIL.search(p.stdout + p.stderr):
            break
        time.sleep(30 * n)
    if p.returncode:
        print(f"base image {img}: FAILED\n" + "\n".join((p.stdout + p.stderr).splitlines()[-40:]))
    return img, p.returncode


def src_targets(c, h):
    """v0.19.10: the Bazel packages among the harness's source paths (a directory with a BUILD file), so every check
    compiles the code the builder may change, even code outside the test command's targets."""
    ck = h.get("check") or {}
    if "bazel" not in str(ck.get("build", "")):
        return []
    src = (ck.get("src") or "").strip("/")
    out = []
    for o in h.get("source_paths") or []:
        o = str(o).strip()
        d = Path(c) / o
        if not d.is_dir() or not ((d / "BUILD").exists() or (d / "BUILD.bazel").exists()):
            continue
        rel = o.strip("/")
        if src:
            if not rel.startswith(src + "/"):
                continue
            rel = rel[len(src) + 1:]
        out.append(f"//{rel}/...")
    return out


def mount_check(feature, clone, h, out, also=(), quick=False):
    """Build + test the working tree in a reusable base image: sources are copied in (read-only mount), the build
    cache lives in a per-feature volume, so only changed targets rebuild. Tests still run with --network none."""
    c = safe_clone(clone)
    ck = h["check"]
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    img, rc = base_image(feature, c, h, out / "base.log")
    if rc:
        return 1
    vol = f"xvt-{feature}-{h['image']}-cache"
    wd, cache = ck["workdir"], ck["cache"]
    prep = (f"mkdir -p {wd} && cp -a /src/. {wd}/ && rm -rf {wd}/.nivi-repo-cache && mkdir -p {cache}/_repo && "
            f"cp -rn /opt/repo-cache/. {cache}/_repo/ 2>/dev/null; "
            f"echo 'common --repository_cache={cache}/_repo' >> /root/.bazelrc; "
            + (f"echo 'build --local_cpu_resources={cpus_of(h)}' >> /root/.bazelrc; " if cpus_of(h) else "")
            + f"cd {wd}")
    mounts = ["-v", f"{c / ck['src']}:/src:ro", "-v", f"{vol}:{cache}", "--label", "nivi.tryout=1",
              *[x for k, v in (ck.get("env") or {}).items() for x in ("-e", f"{k}={v}")]]
    lockf = Path.home() / ".cache" / "nivi" / f"{vol}.lock"
    lockf.parent.mkdir(parents=True, exist_ok=True)
    with open(lockf, "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)          # one build per cache volume at a time
        t0 = time.time()
        for n in range(1, NET_RETRIES + 2):
            also = list(dict.fromkeys([*also, *src_targets(c, h)]))
            extra = f" && bazel build -- {' '.join(also)}" if also and "bazel" in ck["build"] else ""
            p = run(["docker", "run", "--rm", *mounts, *run_extras(h), img, "sh", "-c", f"{prep} && {ck['build']}{extra}"],
                    log=out / "build.log")
            if p.returncode == 0 or n > NET_RETRIES or not NET_FAIL.search(p.stdout + p.stderr):
                break
            print(f"build: network failure, retry {n}/{NET_RETRIES} in {30 * n} s")
            time.sleep(30 * n)
        print(f"build {img} (incremental, cache {vol}): {'ok' if p.returncode == 0 else 'FAILED'} in {time.time() - t0:.0f} s")
        if p.returncode:
            print(digest(out, p.stdout + p.stderr))
            return 1
        uid = f"{os.getuid()}:{os.getgid()}"
        t0 = time.time()
        p = run(["docker", "run", "--rm", "--network", "none", *mounts, *run_extras(h), "-v", f"{out}:/out", img, "sh", "-c",
                 f"{prep} && {{ {(quick_cmd(h) if quick else None) or h['test']['cmd']}; }}; rc=$?; chown -R {uid} /out; exit $rc"], log=out / "test.log")
    summary = junit_summary(out / "junit.xml")
    (out / "summary.json").write_text(json.dumps({"exit": p.returncode, **summary}, indent=1))
    print(f"test {img}: {'PASS' if p.returncode == 0 else 'FAIL'} {summary} in {time.time() - t0:.0f} s")
    if p.returncode:
        print(digest(out, p.stdout + p.stderr))
    return 0 if p.returncode == 0 else 1


def integrate(feature, clone, h, tag, out, also=()):
    """v0.19.3 (B11): integration build + test of the merged commit. Harnesses with an incremental check (mount mode,
    e.g. S-CORE/Bazel) do NOT rebuild from scratch: the gate is the incremental build + all tests (base image + the
    feature's warm Bazel cache volume, tests offline). Only on PASS, the system bench image <tag> is made from the base
    image + this commit's sources + a copy of the warm cache, built incrementally and committed (minutes, ~cache size,
    instead of ~17 min and ~24 GB). Other harnesses: the full build + test as before."""
    if (h.get("check") or {}).get("mode") != "mount":
        if build(feature, clone, h, tag, Path(out) / "build.log"):
            return 1
        return test(feature, h, tag, out)
    # v0.19.10: `also` = every Bazel package the teams own in this repo (e.g. a probe the deployment links), so what is
    # deployed was built at least once before the release candidate
    if mount_check(feature, clone, h, out, also):
        return 1
    # v0.19.7 rule 3c (existing first): the system bench reuses the base image and the warm cache volume that already
    # exist; no copy. The base image is tagged with the commit (a tag costs no disk); bench.json tells B13 to mount
    # the commit's sources (read-only) and the cache volume into it.
    c = safe_clone(clone)
    ck = h["check"]
    img, rc = base_image(feature, c, h, Path(out) / "base.log")
    if rc:
        return 1
    target = image(feature, h, tag)
    subprocess.run(["docker", "tag", img, target], capture_output=True)
    vol = f"xvt-{feature}-{h['image']}-cache"
    wd, cache = ck["workdir"], ck["cache"]
    bench = {"mode": "mount", "image": target, "base": img, "volume": vol, "cache": cache, "src": str(c / ck["src"]),
             "workdir": wd, "env": ck.get("env") or {},
             "prep": (f"mkdir -p {wd} && cp -a /src/. {wd}/ && rm -rf {wd}/.nivi-repo-cache && "
                      f"echo 'common --repository_cache={cache}/_repo' >> /root/.bazelrc")}
    (Path(out) / "bench.json").write_text(json.dumps(bench, indent=1))
    print(f"system bench {target}: base image {img} + cache volume {vol} + sources {bench['src']} (no copy)")
    return 0


FAIL_LINE = re.compile(r"error[:\[]|\bERROR\b|FAILED|FAIL:|Assertion|assert|Traceback|Exception|undefined reference|"
                       r"No such file|not found|Segmentation|Expected|Actual|Which is|Value of", re.I)


def digest(out, text, n_lines=30):
    """What a builder needs from a red run (v0.10, §21.11): the failing test cases with their messages, then the
    error lines of the log, deduplicated; the raw tail only if nothing matched. Full logs stay on disk."""
    out, lines = Path(out), []
    j = out / "junit.xml"
    if j.exists():
        try:
            for t in ET.parse(j).getroot().iter("testcase"):
                bad = [c for c in t if c.tag in ("failure", "error")]
                if bad and len(lines) < 40:
                    msg = (bad[0].get("message") or "") + "\n" + (bad[0].text or "")
                    lines.append(f"FAILED {t.get('classname') or ''} {t.get('name')}:")
                    lines += ["    " + x[:200] for x in dict.fromkeys(y.strip() for y in msg.splitlines() if y.strip())][:8]
        except ET.ParseError:
            pass
    seen, errs = set(), []
    for x in text.splitlines():
        k = re.sub(r"\d+", "#", x.strip())[:160]
        if FAIL_LINE.search(x) and k not in seen:
            seen.add(k)
            errs.append(x[:240])
    errs = errs[-n_lines:] if errs else text.splitlines()[-n_lines:]
    return "\n".join(lines + (["log (error lines):"] if lines else []) + errs +
                     [f"(full logs: {out / 'test.log'}, {out / 'build.log'}; open them only if this is not enough)"])


def junit_summary(path):
    if not Path(path).exists():
        return {"tests": None, "failures": None, "failed": []}
    t = Path(path).read_text(errors="replace")
    failed = re.findall(r'<testcase[^>]*name="([^"]+)"[^>]*status="fail', t) + \
        re.findall(r'<testcase[^>]*name="([^"]+)"[^>]*>\s*<failure', t)
    # attribute order differs per framework (gtest: tests= before failures=; pytest: failures= before tests=)
    tag = re.search(r'<testsuite\b[^>]*>', t)
    attr = lambda k: (lambda m: int(m.group(1)) if m else None)(re.search(rf'\b{k}="(\d+)"', tag.group(0))) if tag else None
    tests, fails, errs = attr("tests"), attr("failures"), attr("errors")
    return {"tests": tests, "failures": (fails + (errs or 0)) if fails is not None else len(failed),
            "failed": sorted(set(failed))}


# ───────────── static analysis (new findings only, compared with the base revision)

def sa_image(feature, clone, h):
    img = image(feature, h, "sa")
    if run(["docker", "image", "inspect", img]).returncode == 0:
        return img
    base = image(feature, h, "baseline")
    if run(["docker", "image", "inspect", base]).returncode != 0:
        die(f"no baseline image {base}; run the baseline step first")
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "Dockerfile").write_text(
            f"FROM {base}\nRUN apt-get update && apt-get install -y --no-install-recommends cppcheck clang-tidy "
            "&& rm -rf /var/lib/apt/lists/*\n")
        p = run(["docker", "build", "-t", img, d])
        if p.returncode:
            die("could not build the static-analysis image:\n" + p.stderr[-2000:])
    return img


def analyse(img, tree, h, files, uid):
    """Run cppcheck + clang-tidy on files (paths relative to the repo) inside img, tree mounted read-only."""
    st = h["static"]
    rel = [f for f in files if (Path(tree) / f).exists()]
    if not rel:
        return []
    cm = st["cmake_dir"]
    src = " ".join(f"/src/{f}" for f in rel if Path(f).suffix in (".cpp", ".cc"))
    hdr = " ".join(f"/src/{f}" for f in rel)
    script = f"""set +e
cmake -S /src/{cm} -B /tmp/b -DCMAKE_EXPORT_COMPILE_COMMANDS=ON >/dev/null 2>&1
cppcheck --enable=warning,performance,portability --inline-suppr --template='{{file}}|{{line}}|{{severity}}|{{id}}|{{message}}' \
  --language=c++ --std=c++17 -I/src/{cm}/include -I/src/{cm}/src {hdr} 2>/out/cppcheck.txt >/dev/null
: > /out/tidy.txt
for f in {src}; do clang-tidy -p /tmp/b --quiet \
  --checks='-*,bugprone-*,cert-*,performance-*,concurrency-*,cppcoreguidelines-init-variables,cppcoreguidelines-pro-type-member-init,-bugprone-easily-swappable-parameters' \
  "$f" >> /out/tidy.txt 2>/dev/null; done
chown -R {uid} /out"""
    with tempfile.TemporaryDirectory() as out:
        run(["docker", "run", "--rm", "--network", "none", "-v", f"{tree}:/src:ro", "-v", f"{out}:/out", img,
             "sh", "-c", script])
        found = []
        for ln in (Path(out) / "cppcheck.txt").read_text(errors="replace").splitlines():
            p = ln.split("|", 4)
            if len(p) == 5:
                found.append({"tool": "cppcheck", "file": p[0].replace("/src/", ""), "line": p[1],
                              "severity": p[2], "rule": p[3], "message": p[4]})
        for m in re.finditer(r"^/src/(\S+?):(\d+):\d+: (warning|error): (.*?) \[([\w.,-]+)\]$",
                             (Path(out) / "tidy.txt").read_text(errors="replace"), re.M):
            found.append({"tool": "clang-tidy", "file": m.group(1), "line": m.group(2),
                          "severity": m.group(3), "rule": m.group(5), "message": m.group(4)})
    return found


def sa(feature, clone, h, base, out):
    c = safe_clone(clone)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    kind = (h.get("static") or {}).get("kind")
    if kind == "bazel-cpp" or (kind in (None, "none") and "bazel" in str((h.get("check") or {}).get("build", ""))):
        return bazel_sa(feature, c, h, base, out)          # v0.20.5: every Bazel harness gets it; `kind: off` opts out
    if h.get("static", {}).get("kind") != "cpp-cmake":
        (out / "static-analysis.json").write_text(json.dumps({"skipped": "no analyser for this harness"}))
        print("static analysis: skipped (no analyser configured)")
        return 0
    ext = tuple(h["static"].get("extensions", [".cpp", ".hpp"]))
    changed = [f for f in subprocess.run(["git", "-C", str(c), "diff", "--name-only", base], capture_output=True,
                                         text=True).stdout.split() if f.endswith(ext)]
    img = sa_image(feature, c, h)
    uid = f"{os.getuid()}:{os.getgid()}"
    now = analyse(img, c, h, changed, uid)
    with tempfile.TemporaryDirectory() as d:
        a = subprocess.run(["git", "-C", str(c), "archive", base], capture_output=True)
        subprocess.run(["tar", "-x", "-C", d], input=a.stdout)
        before = analyse(img, Path(d), h, changed, uid)
    key = lambda f: (f["tool"], f["file"], f["rule"], re.sub(r"\d+", "N", f["message"]))  # noqa: E731
    old = {key(f) for f in before}
    new = [f for f in now if key(f) not in old]
    blocking = [f for f in new if f["severity"] == "error"]
    rep = {"base": base, "changed_files": changed, "new_findings": new, "blocking": blocking,
           "legacy_findings_ignored": len(now) - len(new)}
    (out / "static-analysis.json").write_text(json.dumps(rep, indent=1))
    md = ["# Static analysis (new findings only)", "", f"Base `{base}` · changed files: {len(changed)} · "
          f"new findings: {len(new)} · blocking: {len(blocking)} · legacy ignored: {rep['legacy_findings_ignored']}",
          "", "| Tool | File:line | Severity | Rule | Message |", "|---|---|---|---|---|"]
    md += [f"| {f['tool']} | {f['file']}:{f['line']} | {f['severity']} | {f['rule']} | {f['message']} |" for f in new]
    (out / "static-analysis.md").write_text("\n".join(md) + "\n")
    print(f"static analysis: {len(new)} new findings, {len(blocking)} blocking")
    return 1 if blocking else 0


TIDY_CHECKS = ("-*,bugprone-*,cert-*,performance-*,concurrency-*,cppcoreguidelines-init-variables,"
               "cppcoreguidelines-pro-type-member-init,-bugprone-easily-swappable-parameters")
CC_PY = r'''import json, sys
aq, er = json.load(open(sys.argv[1])), sys.argv[2]
out = []
for a in aq.get("actions", []):
    args = a.get("arguments", [])
    if "-c" in args and args.index("-c") + 1 < len(args):
        out.append({"directory": er, "arguments": args, "file": args[args.index("-c") + 1]})
json.dump(out, sys.stdout)
'''


def changed_lines(c, base, files):
    """{repo-relative file: set of added/changed line numbers} of the working tree against base (new file = all)."""
    out = {}
    d = subprocess.run(["git", "-C", str(c), "diff", "-U0", base, "--", *files], capture_output=True, text=True).stdout
    cur = None
    for ln in d.splitlines():
        if ln.startswith("+++ "):
            cur = ln[6:] if ln.startswith("+++ b/") else None
            out.setdefault(cur, set()) if cur else None
        m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", ln)
        if m and cur:
            s, n = int(m.group(1)), int(m.group(2) or 1)
            out[cur].update(range(s, s + n))
    return out


def tidy_profile(c, src):
    """(config file, label) for clang-tidy: the repo's own .clang-tidy, else the .clang-tidy of the S-CORE module the
    repo pins (score_communication first: S-CORE's coding guideline as its CI enforces it), else the factory's set."""
    own = c / src / ".clang-tidy"
    if own.is_file():
        return own, f"repo `{src}/.clang-tidy`"
    try:
        import module_src
        text = "\n".join(f.read_text(errors="replace") for f in module_src.module_files(c))
        pins = module_src.pins(text)
        for m in ("score_communication", "score_baselibs", *sorted(pins)):
            if m in pins:
                f = module_src.fetch(m, *pins[m]) / ".clang-tidy"
                if f.is_file():
                    return f, f"S-CORE `{m}@{pins[m][1][:12]}/.clang-tidy` (the repo has none)"
    except Exception:  # noqa: BLE001 — no pinned module or no network: fall back
        pass
    return None, "factory default set (no .clang-tidy in the repo or its pinned S-CORE modules)"


def bazel_sa(feature, c, h, base, out):
    """v0.20.5: static analysis for Bazel C++ repos in the warm check image and cache (no extra image): clang-tidy on the
    changed C++ (compile commands from `bazel aquery`), shellcheck on changed shell scripts, ruff on changed Python.
    Only findings on added or changed lines count; shellcheck errors and Python syntax / undefined names block."""
    ck = h["check"]
    src = ck["src"].strip("/")
    diff = subprocess.run(["git", "-C", str(c), "diff", "--name-only", "--diff-filter=AM", base],
                          capture_output=True, text=True).stdout.split()
    inside = [f[len(src) + 1:] for f in diff if f.startswith(src + "/") and (c / f).is_file()]
    cpp = [f for f in inside if f.endswith((".cpp", ".cc"))]
    hdr = [f for f in inside if f.endswith((".h", ".hpp"))]
    shs = [f for f in inside if f.endswith(".sh")]
    pys = [f for f in inside if f.endswith(".py")]
    rep = {"base": base, "changed_files": diff, "new_findings": [], "blocking": [], "legacy_findings_ignored": 0}
    if not (cpp or hdr or shs or pys):
        (out / "static-analysis.json").write_text(json.dumps(rep, indent=1))
        (out / "static-analysis.md").write_text("# Static analysis\n\nNo changed C++, shell or Python files.\n")
        print("static analysis: no changed C++, shell or Python files")
        return 0
    img, rc = base_image(feature, c, h, out / "base.log")
    if rc:
        return 2
    pkgs = set()
    for f in cpp + hdr:
        d = Path(f).parent
        while str(d) not in ("", ".") and not any((c / src / d / b).exists() for b in ("BUILD", "BUILD.bazel")):
            d = d.parent
        pkgs.add(f"//{'' if str(d) == '.' else d}/...")
    wd, cache = ck["workdir"], ck["cache"]
    q = lambda xs: " ".join(f"'{x}'" for x in xs)  # noqa: E731
    hf = "|".join(re.escape(x) for x in hdr) or "^$"
    tidy_cfg, profile = tidy_profile(c, src)            # v0.20.6: the repo's own or S-CORE's pinned .clang-tidy
    tidy_rules = "--config-file=/sa/tidy.yaml" if tidy_cfg else f"--checks='{TIDY_CHECKS}'"
    kinds = "kind(\"cc_(library|binary|test)\", " + " + ".join(sorted(pkgs)) + ")" if pkgs else ""
    script = f"""set +e
mkdir -p {wd} && cp -a /src/. {wd}/ && rm -rf {wd}/.nivi-repo-cache
echo 'common --repository_cache={cache}/_repo' >> /root/.bazelrc; cd {wd}
: > /out/tidy.txt; : > /out/shellcheck.txt; : > /out/ruff.txt
if [ -n "{' '.join(sorted(pkgs))}" ]; then
  T=$(bazel query '{kinds}' 2>/dev/null | tr '\n' ' ')
  bazel build -- $T > /out/sa-build.txt 2>&1
  bazel aquery --output=jsonproto 'mnemonic("CppCompile", {kinds or '//:none'})' > /tmp/aq.json 2>>/out/sa-build.txt
  ER=$(bazel info execution_root 2>/dev/null)
  python3 /sa/cc.py /tmp/aq.json "$ER" > "$ER/compile_commands.json"
  cd "$ER"
  for f in {q(cpp)}; do clang-tidy -p "$ER" --quiet {tidy_rules} --header-filter='{hf}' \\
    --extra-arg=-Wno-unknown-warning-option "$f" >> /out/tidy.txt 2>/dev/null; done
  cd {wd}
fi
[ -n "{' '.join(shs)}" ] && shellcheck -f gcc -x --source-path=SCRIPTDIR -e SC1091 {q(shs)} > /out/shellcheck.txt 2>&1
[ -n "{' '.join(pys)}" ] && ruff check --no-cache --output-format=concise --select E9,F {q(pys)} > /out/ruff.txt 2>&1
chown -R {os.getuid()}:{os.getgid()} /out"""
    with tempfile.TemporaryDirectory() as sd:
        (Path(sd) / "cc.py").write_text(CC_PY)
        if tidy_cfg:
            shutil.copyfile(tidy_cfg, Path(sd) / "tidy.yaml")
        run(["docker", "run", "--rm", "--network", "none", *run_extras(h), "-v", f"{c / src}:/src:ro", "-v",
             f"xvt-{feature}-{h['image']}-cache:{cache}", "-v", f"{sd}:/sa:ro", "-v", f"{out.resolve()}:/out",
             "--label", "nivi.tryout=1", *[x for k, v in (ck.get("env") or {}).items() for x in ("-e", f"{k}={v}")],
             img, "sh", "-c", script], log=out / "sa.log")
    found = []
    norm = lambda p: re.sub(r"^.*/execroot/_main/|^\./|^/src/|^" + re.escape(wd) + "/", "", p)  # noqa: E731
    for m in re.finditer(r"^(\S+?):(\d+):\d+: (warning|error): (.*?) \[([\w.,-]+)\]$",
                         (out / "tidy.txt").read_text(errors="replace"), re.M):
        diag = m.group(5).startswith("clang-diagnostic")     # a compile flag clang-tidy does not know: not a defect
        found.append({"tool": "clang-tidy", "file": f"{src}/{norm(m.group(1))}", "line": m.group(2),
                      "severity": "warning" if diag else m.group(3), "rule": m.group(5), "message": m.group(4)})
    for m in re.finditer(r"^(\S+?):(\d+):\d+: (error|warning|note): (.*?) \[(SC\d+)\]$",
                         (out / "shellcheck.txt").read_text(errors="replace"), re.M):
        found.append({"tool": "shellcheck", "file": f"{src}/{norm(m.group(1))}", "line": m.group(2),
                      "severity": "error" if m.group(3) == "error" else "warning", "rule": m.group(5),
                      "message": m.group(4)})
    for m in re.finditer(r"^(\S+?):(\d+):\d+: ([A-Z]+\d+) (.*)$", (out / "ruff.txt").read_text(errors="replace"), re.M):
        blocking = m.group(3).startswith("E9") or m.group(3) in ("F821", "F822", "F823")
        found.append({"tool": "ruff", "file": f"{src}/{norm(m.group(1))}", "line": m.group(2),
                      "severity": "error" if blocking else "warning", "rule": m.group(3), "message": m.group(4)})
    lines = changed_lines(c, base, sorted({f["file"] for f in found}))
    new = [f for f in found if int(f["line"]) in lines.get(f["file"], ())]
    rep.update(new_findings=new, blocking=[f for f in new if f["severity"] == "error"],
               legacy_findings_ignored=len(found) - len(new))
    (out / "static-analysis.json").write_text(json.dumps(rep, indent=1))
    md = ["# Static analysis (findings on added or changed lines only)", "",
          f"clang-tidy rules: {profile}", "",
          f"Base `{base}` · C++ {len(cpp)} · headers {len(hdr)} · shell {len(shs)} · Python {len(pys)} · new findings: "
          f"{len(new)} · blocking: {len(rep['blocking'])} · on unchanged lines (ignored): {rep['legacy_findings_ignored']}",
          "", "| Tool | File:line | Severity | Rule | Message |", "|---|---|---|---|---|"]
    md += [f"| {f['tool']} | {f['file']}:{f['line']} | {f['severity']} | {f['rule']} | {f['message']} |" for f in new]
    (out / "static-analysis.md").write_text("\n".join(md) + "\n")
    print(f"static analysis: {len(new)} new findings, {len(rep['blocking'])} blocking")
    return 1 if rep["blocking"] else 0


def find_harness(repo, extra=None):
    cands = list((HOME / "harness").glob("*.yaml")) + (list(Path(extra).rglob("harness*.yaml")) if extra else [])
    for f in cands:
        if load(f).get("repo") == repo:
            return f
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("build", "test", "check", "sa", "integrate", "quality", "qnx"):
        p = sp.add_parser(name)
        p.add_argument("--feature", required=True)
        p.add_argument("--harness", required=True)
        if name != "test":
            p.add_argument("--clone", required=True)
        if name in ("build", "test", "integrate"):
            p.add_argument("--tag", required=True)
        if name == "check":
            p.add_argument("--tag", default="dev")
            p.add_argument("--quick", action="store_true", help="v0.23.12: the harness's quick test level (agents)")
        if name == "build":
            p.add_argument("--log")
        if name in ("test", "sa", "check", "integrate", "quality", "qnx"):
            p.add_argument("--out", required=(name not in ("check", "qnx")))
        if name in ("sa", "quality"):
            p.add_argument("--base", required=True)
        if name == "integrate":
            p.add_argument("--also", nargs="*", help="extra Bazel targets to build (the teams' owned packages)")
    p = sp.add_parser("find-harness"); p.add_argument("repo"); p.add_argument("--extra")
    a = ap.parse_args()
    if a.cmd == "find-harness":
        f = find_harness(a.repo, a.extra)
        print(f or "")
        sys.exit(0 if f else 1)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", a.feature):
        die("bad feature slug")
    h = load(a.harness)
    # an agent's own check (no --out: /tmp/nivi-check-*) never waits: it runs inside a session with a Bash time limit
    agent = a.cmd == "check" and not a.out
    if not agent and is_heavy(h, a.cmd, getattr(a, "quick", False)):
        slot = heavy_slot(f"{a.cmd} {Path(a.harness).parent.name}/{h.get('image', '')} ({a.feature})")
        slot.__enter__()          # the kernel releases the lock when this process exits, however it ends
        import atexit
        atexit.register(slot.__exit__)
    if a.cmd == "build":
        sys.exit(1 if build(a.feature, a.clone, h, a.tag, a.log) else 0)
    if a.cmd == "test":
        sys.exit(test(a.feature, h, a.tag, a.out))
    if a.cmd == "check":
        out = a.out or tempfile.mkdtemp(prefix="nivi-check-")
        if not a.tag.startswith("dev"):
            die("check only builds dev* tags")
        if (h.get("check") or {}).get("mode") == "mount":
            rc = mount_check(a.feature, a.clone, h, out, quick=a.quick)
        elif build(a.feature, a.clone, h, a.tag, Path(out) / "build.log"):
            sys.exit(1)
        else:
            rc = test(a.feature, h, a.tag, out, quick=a.quick)
        # v0.25 (L-19): a declared QNX build / boot runs for real in every full check (not in quick or agent checks:
        # they take minutes; agents run `harness.py qnx` on purpose)
        if (h.get("qnx_build") or h.get("qnx_boot")) and not a.quick and not agent:
            import qnx_check
            rc = qnx_check.run_all(a.feature, safe_clone(a.clone), h, out) or rc
        sys.exit(rc)
    if a.cmd == "qnx":
        import qnx_check
        sys.exit(qnx_check.run_all(a.feature, safe_clone(a.clone), h, a.out or tempfile.mkdtemp(prefix="nivi-qnx-")))
    if a.cmd == "integrate":
        sys.exit(integrate(a.feature, a.clone, h, a.tag, a.out, a.also or ()))
    if a.cmd == "sa":
        sys.exit(sa(a.feature, a.clone, h, a.base, a.out))
    if a.cmd == "quality":                  # v0.20.6: coverage, mutation testing, MISRA C++:2023 (scripts/quality.py)
        import quality
        sys.exit(quality.run(a.feature, safe_clone(a.clone), h, a.base, a.out))


if __name__ == "__main__":
    main()
