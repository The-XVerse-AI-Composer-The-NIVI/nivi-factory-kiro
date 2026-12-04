#!/usr/bin/env python3
"""NIVI System Integration Architect (P-006): one adapter per ECU *kind*, so the SIA core never knows a stack.

The ECU catalogue (config.yaml `liverun.ecu_runtime` + knowledge/catalogue/) names each ECU's adapter in `sia.adapter`
(default: `container` when the entry has containers, `host-process` when it has processes, else `stub-only`). A new
stack = a new adapter class + a catalogue entry; the SIA agent, sia.py and the probes stay unchanged.

Interface (every adapter):
  state(bench=None)            {"running": bool, "where": <container|process|->, "detail": str}
  exec(cmd, bench=None)        (rc, output) of a shell command INSIDE the ECU (live: read-only commands only)
  logs(bench=None, tail=200)   recent log text of the ECU
  netns(bench=None)            (container, iface) a SOME/IP sniffer sidecar can join, or None
  can_bench                    True when an isolated copy can run on a bench (else: stand-in from the contract)
  bench_up(bench) / bench_down(bench)
  bench_copy                   (container) catalogue `sia.bench_copy`: the installed ECU run as-is on the bench from
                               its own image with read-only mounts (no build, no tag), same spec as companions
  companions                   catalogue `sia.companions`: containers an ECU needs next to it on a bench (its bridge,
                               ...), started by start_companions(bench) after bench_up, same labels, removed by `down`

`bench.releases[ecu]` (sia.py bench --release ECU=DIR) boots an adapter from released artefacts instead of a build;
`bench.image_override[ecu or ecu.companion]` (--image) names the image to run. An image the bench did not build is
never appended to bench.images (so `down` never removes it).

`bench` is a Bench (sia.py): name xvt-<feature>-sia, own Docker network, own image tags, out dir. Live calls are the
PO's running X-Verse and stay read-only (constitution rule 3b; xv-compose / xvbench semantics): `exec` refuses a live
command that changes state (LIVE_WRITE).
"""
import collections
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

LIVE_WRITE = re.compile(r"\b(kill|slay|stop|restart|rm|reboot|shutdown|mount|umount|mv|cp|dd|tee|chmod|chown|"
                        r"systemctl|docker\s+(run|stop|rm|kill|restart))\b|>")
REGISTRY = {}
NETNS_IMAGE = "python:3.12-alpine"      # busybox ip; the same image as the SOME/IP sniffer (no new image)


def adapter(kind):
    def deco(cls):
        cls.kind = kind
        REGISTRY[kind] = cls
        return cls
    return deco


def sh(cmd, timeout=120, **kw):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)
        return p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        return 124, f"timeout after {timeout}s: {' '.join(map(str, cmd))[:200]}"
    except OSError as e:
        return 127, str(e)


def running_containers():
    rc, out = sh(["docker", "ps", "--format", "{{.Names}}"])
    return set(out.split()) if rc == 0 else set()


def kind_of(entry):
    s = (entry or {}).get("sia") or {}
    if s.get("adapter"):
        return s["adapter"]
    if (entry or {}).get("containers"):
        return "container"
    if (entry or {}).get("processes"):
        return "host-process"
    return "stub-only"


def for_ecu(ecu, entry, ctx=None):
    """The adapter instance of one catalogue ECU (unknown kind -> stub-only, reported, never a crash)."""
    cls = REGISTRY.get(kind_of(entry), REGISTRY["stub-only"])
    return cls(ecu, entry or {}, ctx or {})


class Base:
    kind = "base"
    can_bench = False

    def __init__(self, ecu, entry, ctx):
        self.ecu, self.e, self.ctx, self.s = ecu, entry, ctx, (entry.get("sia") or {})

    def state(self, bench=None):
        return {"running": False, "where": "-", "detail": f"{self.kind}: no runtime"}

    def guard(self, cmd, bench):
        if bench is None and LIVE_WRITE.search(cmd):
            raise PermissionError(f"live {self.ecu}: '{cmd}' changes state; run it on the SIA bench (sia.py bench)")

    def exec(self, cmd, bench=None):
        return 2, f"{self.kind}: no exec"

    def logs(self, bench=None, tail=200):
        return ""

    def netns(self, bench=None):
        return None

    def bench_up(self, bench):
        raise NotImplementedError(f"{self.ecu} ({self.kind}) cannot be copied to a bench: use a contract stand-in "
                                  "(sia.py stub) or read-only live probes")

    def bench_down(self, bench):
        return None

    def describe(self):
        return {"ecu": self.ecu, "adapter": self.kind, "can_bench": self.can_bench, "stack": self.e.get("stack", "")}

    def companion_argv(self, bench, spec):
        """`docker run` argv of one catalogue companion (placeholders {bench} {router} {root} {ecu} {out}). With
        `pre_net` (shell, busybox `ip`), a netns holder `<name>-net` runs it first and the companion joins that netns:
        an address or route the companion image has no tool for (the PVM subnet, an SD multicast route)."""
        vals = {"bench": bench.name, "router": bench.meta.get("router_net", ""), "root": self.ctx.get("root", ""),
                "ecu": self.ecu, "out": str(bench.out), "autoverse": self.ctx.get("autoverse", "")}
        f = (lambda x: str(x).format_map(collections.defaultdict(str, vals)))
        name = f"{bench.name}-{self.ecu}-{spec['name']}"
        img = bench.image_override.get(f"{self.ecu}.{spec['name']}") or spec["image"]
        net = (f"container:{name}-net" if spec.get("pre_net") else
               f"container:{bench.name}-{self.ecu}-{spec['netns']}-net" if spec.get("netns") else bench.network)
        argv = ["docker", "run", "-d", "--name", name, "--network", net, "--label", f"nivi.sia={bench.name}"]
        for c in spec.get("cap_add") or []:
            argv += ["--cap-add", c]
        for m in spec.get("mounts") or []:
            argv += ["-v", f(m)]
        for k, v in (spec.get("env") or {}).items():
            argv += ["-e", f"{k}={f(v)}"]
        if spec.get("workdir"):
            argv += ["-w", spec["workdir"]]
        if spec.get("entrypoint"):
            argv += ["--entrypoint", spec["entrypoint"]]
        argv += [f(x) for x in spec.get("extra_args") or []]
        argv += [img, *[f(x) for x in spec.get("command") or []]]
        holder = None
        if spec.get("pre_net"):
            holder = ["docker", "run", "-d", "--name", f"{name}-net", "--network", bench.network, "--cap-add",
                      "NET_ADMIN", "--label", f"nivi.sia={bench.name}", NETNS_IMAGE, "sh", "-c",
                      f(spec["pre_net"]) + " && sleep infinity"]
        return name, img, argv, holder

    def start_companions(self, bench, key="companions"):
        out = {}
        for spec in self.s.get(key) or []:
            name, img, argv, holder = self.companion_argv(bench, spec)
            if holder:
                rc, o = sh(holder)
                time.sleep(1)
                if rc or f"{name}-net" not in running_containers():
                    raise RuntimeError(f"{self.ecu}: netns of {spec['name']} failed: {o[-200:]} "
                                       f"{sh(['docker', 'logs', f'{name}-net'])[1][-200:]}")
            rc, o = sh(argv)
            if rc:
                raise RuntimeError(f"{self.ecu}: companion {spec['name']} failed: {o[-300:]}")
            time.sleep(float(spec.get("settle_s", 2)))
            if name not in running_containers():
                raise RuntimeError(f"{self.ecu}: companion {spec['name']} exited: {sh(['docker', 'logs', '--tail', '15', name])[1][-400:]}")
            out[spec["name"]] = {"container": name, "image": img}
        return out


@adapter("container")
class Container(Base):
    """A Linux container ECU (S-CORE score-adas, bridge-e2e, OpenSOVD, CAPI, ...). Bench copy: the xvtwin service named
    in `sia.twin_service` (same image, the try-out code snapshot, the twin's own network and router)."""

    @property
    def can_bench(self):
        return bool(self.s.get("twin_service") or self.s.get("bench_copy"))

    def name(self, bench=None):
        if bench is not None and self.s.get("bench_copy"):
            return f"{bench.name}-{self.ecu}-{self.s['bench_copy'][0]['name']}"
        if bench is not None:
            svc = self.s.get("twin_service")
            svc = svc[0] if isinstance(svc, list) else svc
            return f"xvb-{bench.feature}-{svc}" if svc else None
        cs = self.e.get("containers") or []
        return cs[0] if cs else None

    def state(self, bench=None):
        n = self.name(bench)
        up = bool(n) and n in running_containers()
        return {"running": up, "where": n or "-", "detail": "up" if up else "not running"}

    def exec(self, cmd, bench=None):
        self.guard(cmd, bench)
        n = self.name(bench)
        if not n:
            return 2, "no container"
        return sh(["docker", "exec", n, "sh", "-c", cmd], timeout=self.ctx.get("timeout", 60))

    def logs(self, bench=None, tail=200):
        n = self.name(bench)
        return sh(["docker", "logs", "--tail", str(tail), n])[1] if n else ""

    def netns(self, bench=None):
        n = self.name(bench)
        return (n, self.s.get("iface", "eth0")) if n else None

    def bench_up(self, bench):
        if self.s.get("bench_copy"):         # the installed ECU run as-is on the bench (its image, read-only mounts)
            return {"container": self.name(bench), "via": "bench_copy",
                    "containers": self.start_companions(bench, "bench_copy")}
        svc = self.s.get("twin_service")
        svcs = svc if isinstance(svc, list) else [svc]
        bench.twin_services.update(x for x in svcs if x)       # brought up together by Bench.up() (one compose)
        return {"container": self.name(bench), "via": "xvtwin"}


@adapter("qnx-runner")
class QnxRunner(Base):
    """A QNX PVM in QEMU/KVM inside a runner container (the hpc). Live: the enrolled runner, commands through
    `sia.pvm_exec` (ssh into the PVM). Bench: `ctl.sh build` of the try-out vecu folder with the feature's IF archive
    into the bench's own build dir and image tag (never the enrolled tag), started on the bench network with an address
    in the PVM subnet (the PVM address is baked into the image)."""
    can_bench = True

    def name(self, bench=None):
        return f"{bench.name}-{self.ecu}" if bench is not None else (self.e.get("containers") or [None])[0]

    def state(self, bench=None):
        n = self.name(bench)
        if n not in running_containers():
            return {"running": False, "where": n, "detail": "not running"}
        _, h = sh(["docker", "inspect", "--format", "{{.State.Health.Status}}", n])
        return {"running": h.strip() == "healthy", "where": n, "detail": h.strip()}

    def exec(self, cmd, bench=None):
        self.guard(cmd, bench)
        return sh(["docker", "exec", self.name(bench), self.s.get("pvm_exec", "/runner/pvm-exec"), cmd],
                  timeout=self.ctx.get("timeout", 60))

    def logs(self, bench=None, tail=200):
        return sh(["docker", "logs", "--tail", str(tail), self.name(bench)])[1]

    def netns(self, bench=None):
        return (self.name(bench), self.s.get("iface", "br0"))

    def bench_up(self, bench):
        rel = bench.releases.get(self.ecu)
        if rel:
            return self._boot(bench, Path(rel), released=True)
        vecu = Path(self.ctx["root"]) / self.s.get("vecu", f"vecu/{self.ecu}")
        arts = sorted((Path(self.ctx["root"]) / ".qnx-artifacts").glob(self.s.get("archive", "*.tar*")),
                      key=os.path.getmtime)
        if not arts:
            raise RuntimeError(f"{self.ecu}: no IF archive {self.s.get('archive')} in {self.ctx['root']}/.qnx-artifacts")
        bdir = bench.out / f"{self.ecu}-build"
        tag = f"{bench.name}-{self.ecu}"
        env = {**os.environ, "HPC_BUILD_DIR": str(bdir), "HPC_REV": tag,
               "QNX_SDP": str(self.ctx.get("qnx_sdp", "")), "QNX_LICENSE": str(self.ctx.get("qnx_license", ""))}
        extra = [x for a in bench.apps.get(self.ecu, []) for x in ("--app", str(a))]
        rc, out = sh(["bash", str(vecu / "ctl.sh"), "build", "--archive", str(arts[-1]), *extra], timeout=1800, env=env)
        (bench.out / f"{self.ecu}-build.log").write_text(out.replace(str(Path.home()), "~"))
        if rc:
            raise RuntimeError(f"{self.ecu}: ctl.sh build failed (see {self.ecu}-build.log)")
        bench.images.append(f"{self.s.get('image_repo', 'xverse-hpc/hpc-qnx-runner')}:{tag}")
        return {**self._boot(bench, bdir / "qnx.ifs", image=f"{self.s.get('image_repo', 'xverse-hpc/hpc-qnx-runner')}:{tag}"),
                "archive": arts[-1].name, "build": str(bdir)}

    def _boot(self, bench, ifs, image=None, released=False):
        """Run the runner on the bench network with the QNX image file `ifs` (a folder = its qnx.ifs), read-only."""
        ifs = ifs / "qnx.ifs" if ifs.is_dir() else ifs
        if not ifs.is_file():
            raise RuntimeError(f"{self.ecu}: no QNX image {ifs}")
        img = image or bench.image_override.get(self.ecu) or self.s.get("release_image")
        if not img:
            raise RuntimeError(f"{self.ecu}: --release needs the runner image (--image {self.ecu}=IMG or "
                               "catalogue sia.release_image)")
        n = self.name(bench)
        lim = [x for k in ("cpus", "memory") if self.s.get(k) for x in (f"--{k}", str(self.s[k]))]
        rc, out = sh(["docker", "run", "-d", "--name", n, "--network", bench.network, "--device", "/dev/kvm",
                      "--device", "/dev/net/tun", "--cap-add", "NET_ADMIN", *lim, "-v", f"{ifs.parent}:/qnx:ro",
                      "-e", f"HPC_QNX_IMAGE_NAME={ifs.name}", "--label", f"nivi.sia={bench.name}", img])
        if rc:
            raise RuntimeError(f"{self.ecu}: docker run failed: {out[-300:]}")
        for _ in range(30):
            if sh(["docker", "exec", n, "ip", "link", "show", self.s.get("iface", "br0")])[0] == 0:
                break
            time.sleep(1)
        if self.s.get("net_alias"):
            sh(["docker", "exec", n, "ip", "addr", "add", self.s["net_alias"], "dev", self.s.get("iface", "br0")])
        for _ in range(int(self.s.get("health_s", 180)) // 5):
            if self.state(bench)["running"]:
                return {"container": n, "image": img, "qnx_image": ifs.name, "released": released}
            time.sleep(5)
        raise RuntimeError(f"{self.ecu}: bench runner not healthy after {self.s.get('health_s', 180)} s")

    def bench_down(self, bench):
        sh(["docker", "rm", "-f", self.name(bench)])
        if (bench.out / f"{self.ecu}-build").exists():
            shutil.rmtree(bench.out / f"{self.ecu}-build", ignore_errors=True)


@adapter("host-process")
class HostProcess(Base):
    """An ECU that runs as a host process (vcu, CARLA). Not isolatable: live state from the process table, its
    interface is observed on Zenoh (sia.py probe); on a bench it is replaced by a Zenoh stand-in."""

    def state(self, bench=None):
        if bench is not None:
            return {"running": False, "where": "-", "detail": "host process: stand-in on the bench"}
        found = []
        for pat in self.e.get("processes") or []:
            rc, out = sh(["pgrep", "-f", pat])
            if rc == 0:
                found.append(pat)
        return {"running": bool(found), "where": ",".join(found) or "-",
                "detail": "running" if found else "not running"}


@adapter("android")
class Android(Base):
    """AAOS cuttlefish: live state + read-only shell via adb (constitution v1.4: the one X-Verse cuttlefish)."""

    def state(self, bench=None):
        if bench is not None:
            return {"running": False, "where": "-", "detail": "android: stand-in on the bench"}
        rc, out = sh(["adb", "-s", self.e.get("adb", "localhost:6520"), "get-state"], timeout=10)
        return {"running": rc == 0 and "device" in out, "where": self.e.get("adb", "-"), "detail": out.strip()[:80]}

    def exec(self, cmd, bench=None):
        self.guard(cmd, bench)
        if bench is not None:
            return 2, "android has no bench copy"
        return sh(["adb", "-s", self.e.get("adb", "localhost:6520"), "shell", cmd], timeout=30)


@adapter("studio")
class Studio(Base):
    """X-Verse Studio (providers, realizations, XDL). Live: is a launcher / its API up (read-only); bench: none (a
    second Studio with its own data folder is the Studio stand-in, sia.py studio-stub, P-006 step 3)."""

    def state(self, bench=None):
        import socket
        with socket.socket() as s:
            s.settimeout(1)
            up = s.connect_ex(("127.0.0.1", int(self.s.get("api_port", 8881)))) == 0
        return {"running": up, "where": f"127.0.0.1:{self.s.get('api_port', 8881)}", "detail": "API up" if up else "down"}


@adapter("stub-only")
class StubOnly(Base):
    """No runtime known (a new ECU before its first build): the bench uses a stand-in generated from the contract."""


def catalogue(cfg):
    return (cfg.get("liverun") or {}).get("ecu_runtime") or {}
