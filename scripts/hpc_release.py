#!/usr/bin/env python3
"""NIVI operational scripts of the hpc card's QNX image (P-005 §4, 2026-11-14; defects D1 and the conductor's typed steps).

  hpc_release.py release   --feature F --sha S [--ws W] [--dry-run]
        copy the COMPLETE image folder of the try-out build `~/xverse-tryout/<F>/vecu/hpc/build/` (qnx.ifs,
        disk-qemu.vmdk, disk-qemu, id_ed25519, manifest.txt) to `<W>/private/hpc-release/<S>/` (outside git: QNX
        binaries never go in git), verify every sha256 against the source and write `release.sha256`; read-only folder
  hpc_release.py enrol     --release DIR [--feature F] [--ws W] [--dry-run]
        archive the current enrolment record unchanged as `hpc-enrolment-<short digest>-<stamp>.json.archived` (never
        deleted), run the card's own `hpc_host enrol` under `env.sh` (the record's SDP, licence, images and limits are
        kept), and verify the new record points at DIR; on a failed enrol any new record is moved aside as
        `hpc-enrolment.json.failed-<stamp>` and the archived one is put back
  hpc_release.py retire-all --approval "<PO text>" [--feature F] [--ws W] [--dry-run]
        Studio stopped: re-retire every `*.claim.json` run under the CURRENT binding (every Studio deploy invalidates
        the receipts, L-23) with `scripts/recover_platform_registration.py --retire`; each must answer `verified`

Each action appends one line to `<factory>/patches/<F>/APPLIED` (as deploy.sh does). `--dry-run` prints what would be
done and changes nothing. No LLM.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

REQUIRED = ("qnx.ifs", "disk-qemu.vmdk", "disk-qemu", "id_ed25519", "manifest.txt")
KEY = "id_ed25519"
DIGESTS = "release.sha256"
RECORD = "hpc-enrolment.json"
ENROL = ("uv run python -m xverse_studio.providers.autoverse.hpc_host enrol --data-root {data} --qnx-sdp {qnx_sdp} "
         "--qnx-license {qnx_license} --runner-image {runner_image} --qnx-image {qnx_image} --bridge-image "
         "{bridge_image} --cpus {cpus} --memory {memory}")


def stamp():
    return dt.datetime.now().strftime("%Y%m%d-%H%M%S")


def default_ws():
    return Path(nivi_paths._vnext_ws()).resolve()


def data_dir(ws):
    return Path(ws) / "private" / "studio-data"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def release_problems(folder, check_mode=True):
    """[] when the folder holds every file the runner reads (D1) with the key at mode 400, and (if present) every
    digest of `release.sha256` still matches; else one text per problem."""
    d = Path(folder)
    if not d.is_dir():
        return [f"{d}: not a folder"]
    probs = [f"missing {n}" for n in REQUIRED if not (d / n).is_file()]
    if check_mode and (d / KEY).is_file() and (d / KEY).stat().st_mode & 0o777 != 0o400:
        probs.append(f"{KEY} mode {oct((d / KEY).stat().st_mode & 0o777)[2:]}, must be 400 (ssh refuses it)")
    if (d / DIGESTS).is_file():
        for ln in (d / DIGESTS).read_text().splitlines():
            if not ln.strip():
                continue
            want, name = ln.split(None, 1)
            name = name.lstrip("*")
            if (d / name).is_file() and sha256(d / name) != want:
                probs.append(f"{name}: sha256 differs from {DIGESTS}")
    return probs


def applied(feature, text, home=None):
    """Append one line `<ISO time> <text>` to `<factory>/patches/<feature>/APPLIED`; return its path."""
    p = Path(home or os.environ.get("NIVI_HOME") or nivi_paths.HOME) / "patches" / feature / "APPLIED"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.write(f"{dt.datetime.now().astimezone().isoformat(timespec='seconds')} {text}\n")
    return p


def in_env(ws, cmd, timeout=600):
    """Run `cmd` in the workspace's Studio env (`env.sh` + xverse-studio), as studio_preflight.py does."""
    full = f"source {shlex.quote(str(ws))}/env.sh >/dev/null 2>&1 && cd {shlex.quote(str(ws))}/xverse-studio && {cmd}"
    return subprocess.run(["bash", "-c", full], capture_output=True, text=True, timeout=timeout)


def studio_running():
    from studio_preflight import studio_running as sr
    return sr()


# ───────────────────────────── release

def cmd_release(a):
    src = Path(nivi_paths.TRYOUT) / a.feature / "vecu" / "hpc" / "build"
    dst = Path(a.ws) / "private" / "hpc-release" / a.sha
    probs = release_problems(src, check_mode=False)
    if probs:
        return fail(f"source {src} incomplete: " + "; ".join(probs))
    if dst.exists():
        return fail(f"{dst} exists: a release folder is never overwritten (choose another --sha)")
    print(f"release {src} -> {dst}: " + ", ".join(REQUIRED))
    if a.dry_run:
        print("DRY RUN: nothing copied")
        return 0
    dst.mkdir(parents=True)
    lines = []
    for n in REQUIRED:
        shutil.copy2(src / n, dst / n)
        s, d = sha256(src / n), sha256(dst / n)
        if s != d:
            return fail(f"{n}: copy differs from the source (sha256 {d[:12]} != {s[:12]}); {dst} left for inspection")
        os.chmod(dst / n, 0o400 if n == KEY else 0o444)
        lines.append(f"{d}  {n}")
    (dst / DIGESTS).write_text("\n".join(lines) + "\n")
    os.chmod(dst / DIGESTS, 0o444)
    os.chmod(dst, 0o555)
    probs = release_problems(dst)
    if probs:
        return fail(f"{dst}: " + "; ".join(probs))
    qd = sha256(dst / "qnx.ifs")
    p = applied(a.feature, f"RELEASED hpc image folder {src} -> {dst} (qnx.ifs sha256:{qd[:12]}…, {len(REQUIRED)} files, "
                f"digests in {DIGESTS}) by hpc_release.py")
    print(f"OK released {dst} (qnx.ifs sha256:{qd}); logged in {p}")
    return 0


# ───────────────────────────── enrol

def archive_name(record, when=None):
    dig = str(record.get("qnx_digest") or "nodigest").split(":")[-1][:12]
    return f"hpc-enrolment-{dig}-{when or stamp()}.json.archived"


def undo_enrol(rec_f, arch):
    """After a failed enrol: move any new record aside as `<record>.failed-<stamp>` and put the archived one back.
    Returns what really happened (for the REFUSED message)."""
    said = []
    if rec_f.exists():
        aside = rec_f.with_name(f"{rec_f.name}.failed-{stamp()}")
        os.rename(rec_f, aside)
        said.append(f"the new record was moved aside as {aside.name}")
    else:
        said.append("enrol wrote no new record")
    if arch:
        if arch.exists():
            os.rename(arch, rec_f)
            said.append(f"the old record was restored from {arch.name}")
        else:
            said.append(f"the archived record {arch.name} is MISSING: hpc is NOT enrolled now")
    else:
        said.append("there was no old record: hpc is NOT enrolled now")
    return "; ".join(said)


def retire_verified(stdout):
    """(True, '') when the recovery JSON (last JSON line of stdout) has retirements and every one is `verified`
    (a plain substring test would also accept `unverified`); else (False, why)."""
    data = None
    for ln in reversed((stdout or "").strip().splitlines()):
        try:
            data = json.loads(ln)
            break
        except ValueError:
            continue
    if not isinstance(data, dict):
        return False, "no recovery JSON in the output"
    rets = data.get("retirements") or []
    if not rets:
        return False, "no retirements in the recovery JSON"
    bad = [str((x or {}).get("retirement")) if isinstance(x, dict) else repr(x) for x in rets
           if not (isinstance(x, dict) and x.get("retirement") == "verified")]
    return (not bad), ("retirement " + ", ".join(bad) if bad else "")


def cmd_enrol(a):
    rel = Path(a.release).resolve()
    probs = release_problems(rel)
    if probs:
        return fail(f"release {rel} incomplete: " + "; ".join(probs))
    if studio_running():
        return fail("Studio is running: stop it (after stopping any run) before re-enrolling")
    data = data_dir(a.ws)
    rec_f = data / RECORD
    old = json.loads(rec_f.read_text()) if rec_f.is_file() else {}
    args = {k: getattr(a, k) or old.get(k) for k in ("qnx_sdp", "qnx_license", "runner_image", "bridge_image", "cpus",
                                                     "memory")}
    missing = [k for k, v in args.items() if not v]
    if missing:
        return fail("no current record to take them from: give --" + ", --".join(m.replace("_", "-") for m in missing))
    cmd = ENROL.format(data=shlex.quote(str(data)), qnx_image=shlex.quote(str(rel / "qnx.ifs")),
                       **{k: shlex.quote(str(v)) for k, v in args.items()})
    arch = data / archive_name(old) if old else None
    print((f"archive {rec_f} -> {arch}\n" if arch else "") + f"run (env.sh, xverse-studio): {cmd}")
    if a.dry_run:
        print("DRY RUN: nothing changed")
        return 0
    if arch:
        os.rename(rec_f, arch)
    try:
        p = in_env(a.ws, cmd)
    except subprocess.TimeoutExpired as e:
        p = subprocess.CompletedProcess(cmd, 124, "", f"enrol timed out after {e.timeout:.0f} s")
    try:
        new = json.loads(rec_f.read_text()) if rec_f.is_file() else {}
    except ValueError:
        new = {}
    ok = p.returncode == 0 and Path(str(new.get("qnx_image", ""))).parent.resolve() == rel
    if not ok:
        return fail(f"enrol did not produce a record pointing at {rel} (exit {p.returncode}): "
                    f"{(p.stdout + p.stderr).strip()[-600:]}; " + undo_enrol(rec_f, arch))
    lp = applied(a.feature, f"RE-ENROLLED hpc on {rel} (qnx {new.get('qnx_digest', '')[:19]}…)"
                 + (f", old record archived as {arch.name}" if arch else "") + " by hpc_release.py")
    print(f"OK enrolled {rel}; logged in {lp}")
    return 0


# ───────────────────────────── retire-all

def claim_runs(ws):
    root = data_dir(ws) / "platform-runtime" / "autoverse"
    return sorted(f.name[:-len(".claim.json")] for f in root.glob("*.claim.json"))


def retire_cmd(ws, run, approval):
    from studio_preflight import RECOVER
    return (RECOVER.format(ws=ws) + f" --run-id {shlex.quote(run)} --retire --approval-reference "
            + shlex.quote(approval))


def cmd_retire_all(a):
    if not a.approval.strip():
        return fail("--approval needs the PO's words")
    if studio_running():
        return fail("Studio is running: stop it (after stopping any run) before retiring")
    runs = claim_runs(a.ws)
    if not runs:
        print("no claims: nothing to retire")
        return 0
    for rid in runs:
        print("run (env.sh, xverse-studio): " + retire_cmd(a.ws, rid, a.approval))
    if a.dry_run:
        print(f"DRY RUN: {len(runs)} run(s), nothing retired")
        return 0
    bad = []
    for rid in runs:
        p = in_env(a.ws, retire_cmd(a.ws, rid, a.approval))
        ok, why = retire_verified(p.stdout) if p.returncode == 0 else (False, f"exit {p.returncode}")
        if not ok:
            bad.append(rid)
            print(f"FAIL {rid}: {why}: {(p.stdout + p.stderr).strip()[-400:]}")
        else:
            print(f"OK   {rid} verified")
    lp = applied(a.feature, f"RE-RETIRED {len(runs) - len(bad)}/{len(runs)} Studio runs under the current binding "
                 f"(approval: {a.approval})" + (f"; NOT verified: {', '.join(bad)}" if bad else "") + " by hpc_release.py")
    print(f"logged in {lp}")
    return 1 if bad else 0


def fail(msg):
    print("REFUSED: " + msg)
    return 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("release", "enrol", "retire-all"):
        s = sub.add_parser(name)
        s.add_argument("--ws", default=str(default_ws()), help="X-Verse workspace (default: the configured one)")
        s.add_argument("--feature", default="hpc", required=name == "release")
        s.add_argument("--dry-run", action="store_true")
        if name == "release":
            s.add_argument("--sha", required=True, help="release folder name (the build's commit, e.g. 7dc4afe)")
        elif name == "enrol":
            s.add_argument("--release", required=True, help="the release folder (holds qnx.ifs)")
            for k in ("qnx-sdp", "qnx-license", "runner-image", "bridge-image", "cpus", "memory"):
                s.add_argument("--" + k, help="default: the current record's value")
        else:
            s.add_argument("--approval", required=True, help="the PO's approval reference (their words)")
    a = ap.parse_args(argv)
    return {"release": cmd_release, "enrol": cmd_enrol, "retire-all": cmd_retire_all}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
