#!/usr/bin/env python3
"""NIVI Factory Phase B orchestrator: SWE.1 -> SYS.5 after H1, unattended until a human node (design §3, §8, §9).

Deterministic: this script decides the order, the loops and the gates. LLM roles (roles/*.md) only do the work
inside a step, each as a fresh headless `claude -p` session on the Claude subscription (never API keys), or (Kiro
edition, `start REQ --host kiro`) as a Kiro CLI session with a generated custom agent (scripts/llm_host.py).

  start  REQ                  run in the background (log: <workspace>/.phaseb/run.log); returns at once
  run    REQ [--until STEP]   run in the foreground until done, a human node, or STEP
  status REQ                  steps, packages, pending human node
  decide REQ --choice C [--note N]   answer the pending human node, then `start` again
  h2     REQ --by NAME        H2 approval: local tags BL-RC-<UC>-v<ver> in specs and clones
  reopen REQ --package KEY --feedback FILE   PROBLEM flow: rebuild one package from the crews onwards
  replay RUN_DIR              rerun a recorded integration / system bundle (no LLM)
  check-arch REQ              scripted B2 check (agents run it themselves before finishing)

Exit codes of run: 0 done (H2 pending), 3 waiting for a human, 1 error.
"""
import argparse
import faulthandler
import concurrent.futures as cf
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import traceback
import sys
import xml.etree.ElementTree as ET
import tempfile
import threading
import time
from pathlib import Path

import yaml

HOME = Path(os.environ.get("NIVI_HOME") or Path(__file__).resolve().parents[1])
SCRIPTS = HOME / "scripts"
sys.path.insert(0, str(SCRIPTS))
import results  # noqa: E402
import uc_tools  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402  (v0.20: portable paths)
import module_src  # noqa: E402  (v0.20.5: pinned module sources)
import progress  # noqa: E402  (audit 2026-11-14: progress fingerprint per loop turn)
import capabilities  # noqa: E402  (audit 2026-11-14: role capability matrix)
import llm_host  # noqa: E402  (Kiro edition: Phase B sessions on Claude Code or on Kiro CLI)

CFG = nivi_paths.config()      # v0.22: config.yaml + learnt ECU catalogue (knowledge/catalogue)
LIM = CFG.get("limits", {})
MODELS = CFG["models"]
BASE_BRANCH = CFG.get("base_branch", "HEAD")   # v0.26: HEAD = the installed pin of each workspace repo
AUTOVERSE = nivi_paths.AUTOVERSE
NO_PUSH = "nivi-no-push"     # non-existent remote: branch.<nivi/*>.pushRemote (constitution v1.3)
WAIT, DONE = "wait", "done"
STEPS = ["B0-prep", "B2-architecture", "B1-baseline", "B5-crews", "B11-integration", "B13-system",
         "B14-runtime", "B15-docs", "B16-harvest", "B17-audit", "B18-guard", "H2"]
STATE_OF = {"B0-prep": "building", "B2-architecture": "building", "B1-baseline": "building",
            "B5-crews": "building", "B11-integration": "verifying", "B13-system": "verifying",
            "B14-runtime": "verifying", "B15-docs": "verifying", "B16-harvest": "verifying", "B17-audit": "verifying",
            "B18-guard": "verifying", "H2": "H2"}
ALLOWED_PUBLIC_IMAGES = {"eclipse/zenoh:1.3.4", "nicolaka/netshoot:latest", "alpine:3.20"}
LOCK = threading.RLock()   # v0.23.18: re-entrant: save() and log() take it too (0.23.14 team questions deadlocked)
ACT = {}                   # v0.23.19: thread -> {pkg, what, since}: what each team is doing now (heartbeat.json)


def act(what, pkg=None):
    t = threading.get_ident()
    cur = ACT.get(t) or {}
    ACT[t] = {"pkg": pkg or cur.get("pkg"), "what": what, "since": time.time()}


def watchdog(r, stop, interval=15, lock_wait=30, stall_after=6):
    """v0.23.19 watchdog: every `interval` s write .phaseb/heartbeat.json (pid, time, what each team does) and check
    that the state lock can be taken. If it cannot for `stall_after` checks in a row (a deadlock or a thread stuck
    while holding it), dump every thread's stack to .phaseb/stacks-*.txt and write a WATCHDOG line (without the lock),
    so a hang is visible on the board and diagnosable instead of silent."""
    stalled, dumped = 0, False
    while not stop.wait(interval):
        ok = LOCK.acquire(timeout=lock_wait)
        if ok:
            LOCK.release()
            stalled, dumped = 0, False
        else:
            stalled += 1
        hb = {"pid": os.getpid(), "at": now(), "lock_ok": ok, "stalled_checks": stalled,
              "teams": [{"pkg": v["pkg"], "what": v["what"], "secs": int(time.time() - v["since"])}
                        for v in list(ACT.values()) if v.get("pkg")]}
        try:
            tmp = r.dir / "heartbeat.json.tmp"
            tmp.write_text(json.dumps(hb))
            tmp.replace(r.dir / "heartbeat.json")
        except OSError:
            pass
        if stalled >= stall_after and not dumped:
            f = r.dir / f"stacks-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
            with f.open("w") as fh:
                faulthandler.dump_traceback(file=fh, all_threads=True)
            msg = (f"{now()} WATCHDOG Phase B is stuck: its state lock has been held for "
                   f"{stalled * (interval + lock_wait) // 60} min (deadlock or a stuck step); thread stacks: {f}\n")
            for lf in ("events.log", "run.log"):
                with (r.dir / lf).open("a") as fh:
                    fh.write(msg)
            dumped = True
# Thinking effort per role (design §21): high only where judgement is the product, low for routing.
EFFORT = {"curator": "medium", "sw-architect": "high", "trs-writer": "high", "sw-reviewer": "medium", "code-reviewer": "medium", "config-crew": "low",
          "test-writer": "medium", "builder": "medium", "system-validator": "medium", "test-analyst": "low", "team-advisor": "medium",
          **LIM.get("effort", {})}
TOKEN_BUDGET = int(LIM.get("max_context_tokens", 8_000_000))   # per run, context tokens (input + cache)
# Delivery flow (v0.8, §21.9). company (default): contract first, every impacted ECU's teams in parallel, an automatic
# sign-off per ECU at integration, one system integration and one H2. increments (kept for when more tokens are
# available): S0 app -> S1 one ECU -> S2 all ECUs, each increment re-running B2..H2 (about 3-5 M fixed cost each).
def flow_of(r):
    """The request's flow: packages.yaml once B2 seeded it, else requests/REQ/settings.yaml, else config.yaml."""
    f = r.ws / "10-teams" / "packages.yaml"
    if f.exists():
        y = yaml.safe_load(f.read_text()) or {}
        if y.get("flow"):
            return y["flow"]
        if y.get("stage") in ("S0", "S1") or r.st.get("stages"):
            return "increments"
    return settings_of(r.req)["flow"]
S0_MAX_SYS = int(LIM.get("s0_max_sys", 12))   # SYS per in-stage package of an S0 slice; the rest is deferred (§21.4)
# turns per session: context grows every turn, so a long task runs as several short sessions joined by the handoff
TURN_CAP = {"team-advisor": 20, "system-integration-architect": 45, "curator": 30, "sw-architect": 40, "trs-writer": 35, "test-writer": 40, "builder": 40, "system-validator": 40, "config-crew": 30,
            **LIM.get("max_turns", {})}
CONTINUATIONS = int(LIM.get("continuations", 3))


PAUSES = ("usage-limit", "budget", "token-budget", "disk-full")   # stops that are not failed attempts


def disk_full(detail=""):
    return Human("disk-full", "The disk is full: the factory cleaned up what it owns (old factory images and "
                 "containers, dangling images, unused Docker build cache) and it is still not enough. Nothing was lost. "
                 "Free some space (log: ~/xverse-factory/journal/disk-cleanup.log, check: diskguard.py status), "
                 "then continue." + (f"\n{detail.strip()[-600:]}" if detail else ""),
                 ["Continue (space was freed)", "Stop here"])


def disk_ok():
    """v0.13: clean up before every agent session when disk is low (diskguard.py); pause the run if still full."""
    import diskguard
    ok, rep = diskguard.ensure()
    if not ok:
        raise disk_full(rep)



def stop_group(pg):
    """v0.23.11: stop what is left of an LLM session's process group (background harness checks: SIGTERM reaches
    the `docker run` client, which stops its --rm container)."""
    import signal
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pg, sig)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(10 if sig == signal.SIGTERM else 0)

def lock_alive(lk):
    """v0.27 (REQ-002 04:25): a run lock counts only while its pid lives (a stopped run left run.lock, so the reopen
    did not move the run to the new release). v0.27.1 (audit #16): and only while that pid is a Phase B run
    (nivi_paths.lock_alive: exists + pid alive + cmdline contains phaseb.py); every run.lock check uses this."""
    return nivi_paths.lock_alive(lk)


class Human(Exception):
    """Stop at a human node."""

    def __init__(self, node, question, options, context=""):
        super().__init__(question)
        self.node, self.question, self.options, self.context = node, question, options, context


def now():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


SCRIPT_TIMEOUT = int(LIM.get("script_timeout_min", 240)) * 60


def session_cap_min(role):
    """v0.27.1 (audit #23): wall-clock cap of one LLM session in minutes: limits.llm_timeout_min_by_role.<role>, else
    limits.llm_timeout_min (default 45)."""
    return int((LIM.get("llm_timeout_min_by_role") or {}).get(role) or LIM.get("llm_timeout_min", 45))


def sh(cmd, cwd=None, check=False, timeout=None, env=None, input=None):
    # v0.23.19: no script waits forever (a stuck command becomes an error the crew reports, not a silent hang)
    t, before = threading.get_ident(), None
    if ACT.get(t, {}).get("pkg"):
        before = ACT[t]["what"]
        c_ = cmd if isinstance(cmd, str) else " ".join(map(str, cmd))
        if "harness.py" in c_ or len(c_) > 0 and not c_.startswith("git"):
            act("script: " + re.sub(r"\s+", " ", c_.replace(str(Path.home()), "~"))[:140])
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout or SCRIPT_TIMEOUT, env=env,
                           input=input, shell=isinstance(cmd, str))
    except subprocess.TimeoutExpired as e:
        # v0.27.1 (audit #12): a timeout is a failed command (rc 124, like timeout(1)), never a crash of Phase B
        # (drive 30 min, rcdeploy, ecu_health_gate raised out of the step and left the run in ERROR)
        dec = (lambda b: b.decode(errors="replace") if isinstance(b, bytes) else (b or ""))
        p = subprocess.CompletedProcess(cmd, 124, dec(e.stdout), dec(e.stderr) +
                                        f"\nTIMEOUT: NIVI sh() stopped the command after {e.timeout:.0f} s\n")
    finally:
        if before is not None:
            act(before)
    if p.returncode == 5 and "DISK-FULL" in (p.stderr or ""):
        raise disk_full(p.stderr)
    if check and p.returncode:
        raise RuntimeError(f"command failed ({p.returncode}): {cmd}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p


def git(repo, *args, check=True):
    p = sh(["git", "-C", str(repo), "-c", "user.name=NIVI Factory", "-c", "user.email=nivi-factory@localhost",
            *args], check=check)
    return p.stdout.strip()


def guard_path(p):
    p = Path(p).expanduser().resolve()
    if p == AUTOVERSE or AUTOVERSE in p.parents:
        raise RuntimeError(f"golden rule: {p} is inside ~/autoverse")
    return p


# ───────────────────────────── state

class Run:
    def __init__(self, req):
        self.req = req
        rs = yaml.safe_load((HOME / "requests" / req / "state.yaml").read_text())
        self.request = rs
        if not rs.get("workspace"):
            raise SystemExit(f"{req} has no workspace yet")
        self.ws = guard_path(rs["workspace"])
        self.feature = rs["feature"]
        self.root = guard_path(nivi_paths.TRYOUT / self.feature)
        self.dir = self.ws / ".phaseb"
        self.dir.mkdir(exist_ok=True)
        self.sf = self.dir / "state.yaml"
        self.st = yaml.safe_load(self.sf.read_text()) if self.sf.exists() else {
            "req": req, "feature": self.feature, "created": now(), "steps": {}, "packages": {}, "visits": 0,
            "pending": None, "decisions": {}, "loops": {}, "runs": {}}
        bm = settings_of(req)["budget_m"]
        if bm and "token_budget" not in self.st:          # v0.22: the PO's budget for this request
            self.st["token_budget"] = int(bm * 1_000_000)

    def save(self):
        with LOCK:
            tmp = self.sf.with_suffix(".tmp")
            tmp.write_text(yaml.safe_dump(self.st, sort_keys=False, allow_unicode=True, width=120))
            tmp.replace(self.sf)

    def log(self, msg):
        line = f"{now()} {msg}"
        print(line, flush=True)
        with LOCK, (self.dir / "events.log").open("a") as f:
            f.write(line + "\n")

    def request_state(self, step, note=""):
        sh([str(SCRIPTS / "nivi_state.py"), "set", self.req, "--state", STATE_OF.get(step, "building"),
            "--step", step, "--note", note[:200]])

    @property
    def uc_file(self):
        ucs = sorted(self.ws.glob("UC-*.md"))
        if not ucs:
            raise RuntimeError(f"no UC-*.md in {self.ws}")
        return ucs[0]

    def decision(self, node):
        return self.st["decisions"].pop(node, None)

    # ── LLM node: one fresh headless Claude session

    def llm(self, role, tier, task_class, prompt, cwd, writes=(), deny=(), add_dirs=(), bash=(), attempt=1,
            package=None, read_only=False):
        budget = self.st.get("budget", LIM.get("max_llm_visits", 80))
        disk_ok()
        with LOCK:
            if self.st["visits"] >= budget:
                raise Human("budget", f"The run used its budget of {budget} LLM node visits.",
                            ["Raise the budget by 40 and continue", "Stop here"])
            used = self.st.get("tokens", {}).get("context", 0)
            if used >= self.st.get("token_budget", TOKEN_BUDGET):
                raise Human("token-budget", f"The run used {used / 1e6:.1f} M context tokens (budget "
                            f"{self.st.get('token_budget', TOKEN_BUDGET) / 1e6:.1f} M). Check `tokens.py` before going on.",
                            ["Raise the token budget by 3 M and continue", "Stop here"])
            self.st["visits"] += 1
            n = self.st["visits"]
        model = MODELS[tier] if tier in MODELS else tier
        act(f"{role} session {n:03d} ({model})")
        cap = TURN_CAP.get(role)
        if not read_only:
            ff = facts_of(self)[0]
            ff.parent.mkdir(parents=True, exist_ok=True)
            writes = (*writes, ff.parent)
            prompt += (f"\n\nShared facts file: `{ff}` (in your brief when there is one). Append one line per new verified (or `notes.py add`), "
                       "reusable fact (exact build / test command, path, gotcha, log format); never opinions or progress.")
        if cap:
            prompt += (f"\n\nTurn budget: this session ends after {cap} turns. Batch independent reads. If you are near turn "
                       f"{cap - 6} with work left, stop at a clean point (files saved, after a harness result, never "
                       "mid-edit): update the handoff (done / next) and the facts file, and finish with status \"continue\".")
        sysfile = self.dir / "logs" / f"{n:03d}-{role}.system.md"
        sysfile.parent.mkdir(exist_ok=True)
        sysfile.write_text((HOME / "roles" / "_common.md").read_text() + "\n\n" + (HOME / "roles" / f"{role}.md").read_text())
        tools = ["Read", "Glob", "Grep", "Bash(xverse-kb:*)", "Bash(score-kb:*)", f"Bash({SCRIPTS / 'notes.py'}:*)",
                 f"Bash({SCRIPTS / 'uc_tools.py'} blocks:*)", f"Bash({SCRIPTS / 'uc_tools.py'} index:*)", "Bash(git diff:*)",
                 "Bash(git log:*)", "Bash(git status:*)", "Bash(git show:*)", "Bash(ls:*)", *READ_ONLY_BASH, *bash]
        if not read_only:
            tools += ["Edit", "Write", "MultiEdit"]
        hook = {"hooks": {"PreToolUse": [{"matcher": "Write|Edit|MultiEdit|NotebookEdit|Bash|Read|Grep|Glob", "hooks": [
            {"type": "command", "command": f"python3 {SCRIPTS / 'agent-guard.py'}"}]}]}}
        cmd = ["claude", "-p", prompt, "--model", model, "--append-system-prompt-file", str(sysfile),
               "--permission-mode", "acceptEdits", "--allowedTools", *tools,
               "--disallowedTools", "Agent", "Task", "WebFetch", "WebSearch", "NotebookEdit",
               *(["Edit", "Write", "MultiEdit"] if read_only else []),
               "--settings", json.dumps(hook), "--output-format", "stream-json", "--verbose", "--no-session-persistence",
               "--effort", EFFORT.get(role, "medium"), *(["--max-turns", str(cap)] if cap else []),
               # lean session: no MCP servers, no skills / slash commands, only the tools a role needs
               # (fixed prefix per turn 22.9k -> 9.5k tokens, measured 2026-11-01)
               "--strict-mcp-config", "--disable-slash-commands", "--exclude-dynamic-system-prompt-sections",
               "--tools", "Read", "Glob", "Grep", "Bash", *([] if read_only else ["Edit", "Write", "MultiEdit"])]
        for d in {str(cwd), *map(str, writes), *map(str, add_dirs), str(HOME / "skills")}:    # skills: read-only refs
            cmd += ["--add-dir", d]
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_API") and k != "ANTHROPIC_AUTH_TOKEN"}
        env["NIVI_WRITE_ROOTS"] = "" if read_only else ":".join(str(Path(w)) for w in writes)
        env["NIVI_DENY_PATHS"] = ":".join(str(Path(d)) for d in deny)
        host = llm_host.host_of(self.st, CFG)
        kiro_agent_file = None
        if host == "kiro":      # Kiro edition: the same session as a Kiro CLI custom agent (scripts/llm_host.py)
            if not llm_host.available():
                with LOCK:
                    self.st["visits"] -= 1
                raise Human("kiro-cli", f"Kiro is the LLM host of this run, but `{llm_host.KIRO_BIN}` is not on PATH.",
                            ["Install Kiro CLI, `kiro-cli login`, then continue", "Stop here"])
            model = llm_host.kiro_model(model, CFG)
            work = {str(cwd), *map(str, writes), *map(str, add_dirs)}
            agent = llm_host.kiro_agent(
                llm_host.agent_name(self.req, n, role), role, sysfile, model, tools,
                read_dirs=work | {str(HOME / "skills"), str(HOME / "roles"), str(HOME / "knowledge")},
                write_dirs=[str(w) for w in writes] or [str(cwd)], read_only=read_only, guard=SCRIPTS / "agent-guard.py",
                guard_env={**{k: env[k] for k in ("NIVI_WRITE_ROOTS", "NIVI_DENY_PATHS")},
                           "NIVI_READ_ONLY": "1" if read_only else "0"})
            kiro_agent_file = llm_host.write_agent(agent)
            cmd = llm_host.kiro_cmd(agent["name"], prompt, model, EFFORT.get(role, "medium"))
            env = llm_host.kiro_env(env)
        # v0.23.16: a harness run in the foreground may take longer than Claude Code's 10-min Bash cap; with the cap it
        # was moved to the background and the agent started a second run (XV-STUDIO 065, timeout). Allow up to the
        # session limit minus 5 min.
        cap_min = session_cap_min(role)      # v0.27.1 (audit #23): per role (config limits.llm_timeout_min_by_role)
        bash_ms = str(max(10, int(cap_min) - 5) * 60_000)
        env["BASH_DEFAULT_TIMEOUT_MS"] = env["BASH_MAX_TIMEOUT_MS"] = bash_ms
        self.log(f"LLM {n:03d} {role} ({tier}) {package or ''} attempt {attempt}")
        t0 = dt.datetime.now()
        # stream the session live to logs/NNN-role.stream.jsonl (the board shows it as the agent's shell); the
        # last `result` event is the same JSON that --output-format json returns
        stream = self.dir / "logs" / f"{n:03d}-{role}.stream.jsonl"
        with open(stream, "w") as sf:
            # v0.23.11 (REQ-002 039): own process group, and the whole group is stopped when the session ends, so a
            # background `harness.py check` the agent started does not keep running as an orphan (two orphaned
            # Studio test runs competed with the next session's run and caused timing flakes)
            try:
                p = subprocess.Popen(cmd, cwd=str(cwd), env=env, stdout=sf, stderr=subprocess.PIPE, text=True,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
            except OSError:
                if kiro_agent_file:      # never leave a generated agent in the user's ~/.kiro/agents
                    kiro_agent_file.unlink(missing_ok=True)
                raise
            pg = p.pid
            timed_out = False
            try:
                _, p.stderr_text = p.communicate(timeout=60 * cap_min)
            except subprocess.TimeoutExpired:
                p.kill()
                _, p.stderr_text = p.communicate()
                p, timed_out = None, True
            finally:
                stop_group(pg)
                if kiro_agent_file:
                    kiro_agent_file.unlink(missing_ok=True)
        out = ""
        if host == "kiro":
            kj = llm_host.parse_kiro(stream.read_text(errors="replace"), p.stderr_text if p else "",
                                     p.returncode if p else 124)
            out = json.dumps({"type": "result", "result": kj["result"], "is_error": kj["is_error"], "usage": {},
                              "num_turns": 0, "host": "kiro", "limit": kj["limit"], "stderr": kj["stderr"]})
        for ln in ([] if host == "kiro" else reversed(stream.read_text(errors="replace").splitlines())):
            if '"result"' in ln:
                try:
                    if json.loads(ln).get("type") == "result":
                        out = ln
                        break
                except ValueError:
                    pass
        if p is not None:
            p.stderr = p.stderr_text
        wall = (dt.datetime.now() - t0).total_seconds()
        (self.dir / "logs" / f"{n:03d}-{role}.out.json").write_text(out or (p.stderr if p else "timeout"))
        text, err, use, capped = "", None, "", False
        try:
            j = json.loads(out)
            capped = j.get("subtype") == "error_max_turns"
            text, err = j.get("result", "") or "", j.get("is_error")
            u = j.get("usage") or {}
            ctx = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
            with LOCK:
                t = self.st.setdefault("tokens", {"context": 0, "output": 0})
                t["context"] += ctx
                t["output"] += u.get("output_tokens", 0)
            use = f" [{j.get('num_turns', 0)} turns, ctx {ctx / 1e6:.2f} M, out {u.get('output_tokens', 0) / 1e3:.0f} k]"
            if host == "kiro":
                use = " [kiro: no per-session usage reported]"
                if j.get("limit"):
                    text += f"\nKIRO-LIMIT: hit your Kiro usage limit ({j['limit']})"
                if err and not text.strip():
                    text = j.get("stderr", "")
        except Exception:  # noqa: BLE001
            err = True
            text = out[-4000:] if out else (p.stderr[-4000:] if p else "timeout")
        if "DISK-FULL" in (text or ""):             # the agent's harness check could not free enough disk
            with LOCK:
                self.st["visits"] -= 1
            self.log(f"LLM {n:03d} {role}: disk full")
            raise disk_full()
        lim = re.search(r"hit your [^.\n]*limit[^\n]*", text or "")
        if lim:
            with LOCK:
                self.st["visits"] -= 1
            self.log(f"LLM {n:03d} {role}: subscription usage limit ({lim.group(0)[:120]})")
            raise Human("usage-limit", f"{'Kiro' if host == 'kiro' else 'Claude subscription'} usage limit reached: {lim.group(0)[:160]}. "
                        "Nothing was lost; the step restarts from where it stopped.",
                        ["Continue after the reset", "Stop here"])
        res = {"status": "error", "summary": "no NIVI-RESULT line"}
        m = re.findall(r"NIVI-RESULT:\s*(\{.*\})\s*$", text, re.M)
        if m:
            try:
                res = json.loads(m[-1])
            except json.JSONDecodeError:
                res = {"status": "error", "summary": "unparseable NIVI-RESULT"}
        if capped and res["status"] == "error":
            res = {"status": "continue", "summary": f"turn cap {cap} reached"}
        res = self.time_cap(res, timed_out, role, package, cap_min)     # v0.27.1 (audit #23)
        if err and res["status"] == "error":
            res["summary"] = f"session error: {text[-300:]}"
        res["text"] = re.sub(r"\n?NIVI-RESULT:.*$", "", text, flags=re.M).strip()
        ok = res["status"] in ("done", "GO", "APPROVE")
        if res["status"] == "continue":   # not an attempt outcome: the next session continues the same attempt
            self.log(f"LLM {n:03d} {role} -> continue{use}: {str(res.get('summary', ''))[:160]}")
            return res
        sh([str(SCRIPTS / "journal.py"), "add", "--req", self.req, "--run", self.st["created"], "--feature",
            self.feature, "--role", role, "--task-class", task_class, "--model", model, "--attempt", str(attempt),
            "--outcome", "pass" if ok else "fail", *([] if ok else ["--failure", "review-reject" if res["status"] in
                                                                     ("RETURN", "REJECT") else "other"]),
            *(["--package", package] if package else []), "--wall-s", f"{wall:.0f}",
            "--summary", str(res.get("summary", ""))[:200]])
        self.log(f"LLM {n:03d} {role} -> {res['status']}{use}: {str(res.get('summary', ''))[:160]}")
        return res

    def time_cap(self, res, timed_out, role, package, cap_min):
        """v0.27.1 (audit #23): a session ended by the time cap with no NIVI-RESULT is not a failed attempt the first
        time: it becomes `continue` (llm_c resumes it from the handoff and the work on disk). A second cap in a row
        for the same role and package counts as before (error)."""
        key = f"{role}:{package or '-'}"
        with LOCK:
            tc = self.st.setdefault("time_capped", {})
            if not timed_out or res.get("status") != "error":
                tc.pop(key, None)
                return res
            first = not tc.get(key)
            tc[key] = tc.get(key, 0) + 1
        if first:
            self.log(f"LLM {role} {package or ''}: ended by the {cap_min}-min session cap without a result: continues "
                     "(not counted as an attempt)")
            return {"status": "continue", "summary": f"session time cap {cap_min} min reached"}
        return res

    def llm_c(self, role, tier, task_class, prompt, cwd, resume_hint=None, **kw):
        """llm() with turn-cap continuations: when a session stops at its turn budget (status `continue`), a fresh
        session continues the same attempt from the handoff, the facts file and the work on disk."""
        res = self.llm(role, tier, task_class, prompt, cwd, **kw)
        for k in range(1, CONTINUATIONS + 1):
            if res["status"] != "continue":
                return res
            hint = resume_hint() if resume_hint else ""
            res = self.llm(role, tier, task_class, prompt + (
                f"\n\nCONTINUATION {k}/{CONTINUATIONS}: an earlier session of this same task stopped at its turn budget. "
                "Do not start over and do not re-read what the handoff and the facts file already tell you: read the "
                f"handoff, check the work already on disk, and continue from it. {hint}"), cwd, **kw)
        if res["status"] == "continue":
            res = {**res, "status": "error", "summary": f"unfinished after {CONTINUATIONS} continuations"}
        return self.boundary_desk(role, tier, task_class, prompt, cwd, res, kw)

    def boundary_desk(self, role, tier, task_class, prompt, cwd, res, kw):
        """P-006 Entry 3 (PO 2026-11-15: "if teams have doubts outside their own black box, they can ask"): a team
        session blocked with reason `boundary` asks the SIA; the SIA answers by experiment (fact -> shared facts file,
        lesson -> harvest, contract change -> CR draft) and the same session runs again with the answer. No attempt
        counts; a question the SIA cannot settle goes on as `other` (the normal blocked routing: the PO)."""
        n = 0
        while (role in TEAM_SESSION_ROLES and res.get("status") == "blocked" and blocked_reason(res) == "boundary"
               and n < SIA_DESK_ROUNDS):
            n += 1
            q = str(res.get("boundary_question") or res.get("summary") or "").strip()[:2000]
            ok, path, txt = sia_desk(self, role, kw.get("package") or "shared", q)
            if not ok:
                return {**res, "reason": "other", "summary": f"boundary question not settled by the SIA ({path}): "
                        f"{res.get('summary')}"}
            ans = txt.split("## Answer", 1)[-1][:2500]
            res = self.llm(role, tier, task_class, prompt + (
                f"\n\nBOUNDARY ANSWER {n} from the System Integration Architect (settled by experiment; the fact is also "
                f"in the shared facts file). Question file: {path}\n## Answer{ans}\nContinue your task with this fact; "
                "do not ask the same question again."), cwd, **kw)
        if res.get("status") == "blocked" and blocked_reason(res) == "boundary":
            res = {**res, "reason": "other"}
        return res

    def ladder(self, task_class, model, attempt):
        p = sh([str(SCRIPTS / "journal.py"), "next", task_class, "--model", model, "--attempt", str(attempt)])
        return p.stdout.split("\t")[0].strip()

    def start_tier(self, task_class):
        return sh([str(SCRIPTS / "journal.py"), "tier", task_class]).stdout.split("\t")[0].strip()


def refund_on_limit(r, undo):
    """A usage-limit or budget stop is not a failed attempt: give back the round / attempt the caller already
    counted (the budget checks raise before the LLM session runs)."""
    class _R:
        def __enter__(self):
            return self

        def __exit__(self, et, ev, tb):
            if et is Human and ev.node in PAUSES:
                undo()
                r.save()
            return False
    return _R()


# ───────────────────────────── helpers on the spec

def packages(r):
    f = r.ws / "10-teams" / "packages.yaml"
    return yaml.safe_load(f.read_text()) if f.exists() else None


def in_stage(r):
    return [p for p in packages(r)["packages"] if p.get("in_stage")]


def team_dir(r, p):
    return r.ws / "10-teams" / p["ecu"] / p["team"]


def clone_of(r, p):
    return guard_path(r.root / p["repo"])


def harness_of(r, p):
    if p.get("harness"):
        return r.ws / p["harness"]
    f = sh([str(SCRIPTS / "harness.py"), "find-harness", p["repo"]]).stdout.strip()
    return Path(f) if f else None


def tag_of(p):
    return "dev-" + re.sub(r"[^a-z0-9-]", "-", f"{p['ecu']}-{p['team']}".lower())


def harness_cmd(r, p, out=None, quick=False):
    """quick (v0.23.12, two test levels): the command the AGENTS run; it adds --quick only when the package harness
    declares a quick level. The orchestrator's own checks (C3, C4) call it without quick = the full suite."""
    q = quick and has_quick(r, p)
    return (f"{SCRIPTS / 'harness.py'} check --feature {r.feature} --clone {clone_of(r, p)} "
            f"--harness {harness_of(r, p)} --tag {tag_of(p)}" + (" --quick" if q else "") + (f" --out {out}" if out else ""))


def qnx_note(r, p):
    """v0.25.1 (REQ-002 builder 102 spent ~5 turns looking for how to run the QNX check): the exact command."""
    try:
        hy = yaml.safe_load(Path(harness_of(r, p)).read_text()) or {}
    except (OSError, yaml.YAMLError, TypeError):
        return ""
    if not (hy.get("qnx_build") or hy.get("qnx_boot")):
        return ""
    return (f" QNX = `{SCRIPTS / 'harness.py'} qnx --feature {r.feature} --clone {clone_of(r, p)} --harness "
            f"{harness_of(r, p)}` runs this package's real QNX build/boot with the machine's SDP (5-15 min, foreground, "
            "result in junit-qnx.xml + qnx-*.log): run it once before you finish; every full check runs it too "
            "(guide 11).")



SIA_BASH = [f"Bash({SCRIPTS / 'sia.py'}:*)", f"Bash({SCRIPTS / 'xvbench.py'} status:*)",
            f"Bash({SCRIPTS / 'xvbench.py'} samples:*)", f"Bash({SCRIPTS / 'xvbench.py'} logs:*)",
            f"Bash({SCRIPTS / 'xvbench.py'} sniff:*)", f"Bash({SCRIPTS / 'someip_lint.py'}:*)",
            "Bash(docker ps:*)", "Bash(docker logs:*)", "Bash(docker inspect:*)", "Bash(docker network inspect:*)"]
SIA_DESK_ROUNDS = 2
TEAM_SESSION_ROLES = ("sw-architect", "trs-writer", "test-writer", "builder", "config-crew")


def sia_session(r, task, extra, writes=(), attempt=1):
    """P-006: one System Integration Architect session (Opus: it reasons across every ECU; its tools are scripts)."""
    sd = r.ws / "03-system-architecture" / "sia"
    sd.mkdir(parents=True, exist_ok=True)
    return r.llm("system-integration-architect", "opus", "integration",
                 f"SIA task `{task} {r.req}` (feature {r.feature}, spec workspace {r.ws}, try-out root {r.root}). Your tool: "
                 f"`{SCRIPTS / 'sia.py'}` (read `--help` once). The PO's X-Verse is read-only for you (`--where live`); no "
                 f"bench in Phase B unless config sia.standing_po_go is set. {extra}",
                 cwd=r.ws, writes=[sd, r.ws / "10-teams", r.ws / "90-harvest", r.ws / "changes", *writes],
                 add_dirs=[r.root, HOME, nivi_paths.XVERSE_KB], bash=SIA_BASH, attempt=attempt)


def sia_desk(r, role, pkg, q):
    """P-006 Entry 3: file the boundary question, let the SIA answer it; (answered, question file, its text)."""
    p = sh([sys.executable, str(SCRIPTS / "sia.py"), "ask", r.req, "--pkg", pkg, "--text", q or "(no text)", "--by", role])
    m = re.search(r"asked: (\S+boundary-q-(\d+)\.md)", p.stdout)
    if not m:
        r.log(f"BOUNDARY QUESTION {pkg} ({role}) could not be filed: {(p.stdout + p.stderr)[-200:]}")
        return False, "-", ""
    path, n = m.group(1), m.group(2)
    r.log(f"BOUNDARY QUESTION {pkg} #{n} ({role}) -> SIA: {q[:200]}")
    res = sia_session(r, "desk", f"Answer the open boundary question {path} (team {pkg}, asked by its {role}) by "
                      f"experiment, then close it with `sia.py answer {r.req} --pkg {pkg} --n {n} --answer ... --evidence "
                      "... --fact ...` (add --lesson / --contract-change when it is one). If it cannot be settled now, "
                      "leave it open and say what is needed.")
    txt = Path(path).read_text() if Path(path).exists() else ""
    ok = "Status: answered" in txt
    r.log(f"BOUNDARY ANSWER {pkg} #{n}: {'answered' if ok else 'NOT settled'} ({str(res.get('summary'))[:160]})")
    return ok, path, txt


def qnx_bash(r, p):
    """v0.28.1 (REQ-002 16:09, SCORE-COM test writer blocked twice): qnx_note tells the agent to run `harness.py qnx`,
    but no role was allowed to; the PO's "allow the QNX run" could not take effect. Allowed exactly when qnx_note is
    shown (the package harness has qnx_build / qnx_boot)."""
    return [f"Bash({SCRIPTS / 'harness.py'} qnx:*)"] if qnx_note(r, p) else []

QUICK_NOTE = (" HARNESS is the QUICK test level (your package's tests + the existing tests of the modules it touches, "
              "minutes): run it in the foreground (it may take up to ~30 min; never run it in the background and never start a "
              "second run while one is running) and read its result before you finish. After your session Phase B "
              "runs the FULL suite in a clean container; a failure there comes back to you with the test names.")


def has_quick(r, p):
    try:
        h = yaml.safe_load(Path(harness_of(r, p)).read_text()) or {}
    except Exception:  # noqa: BLE001
        return False
    q = h.get("quick")
    return bool((q.get("cmd") if isinstance(q, dict) else q))


def block_sha(b):
    return hashlib.sha256(uc_tools.norm(b["raw"]).encode()).hexdigest()[:16]


def fill_copy_checksums(r):
    uc = uc_tools.parse(r.uc_file)
    ver = uc["control"].get("Version", "?")
    sys_blocks = {b["id"]: b for b in uc["blocks"] if b["kind"] == "SYS"}
    for trs in (r.ws / "10-teams").rglob("TRS-*.md"):
        t = trs.read_text()

        def rep(m):
            b = sys_blocks.get(m.group(1))
            if not b:
                return m.group(0)
            sec = b["subsection"] or b["section"]
            return f"#### {m.group(1)} — {m.group(2).strip()}  ·  copy of {uc['control'].get('UC ID', r.uc_file.stem[:6])} v{ver} §{sec}  ·  sha256:{block_sha(b)}"
        t2 = re.sub(r"^#### (SYS-\d+) — (.*?)\s+·\s+copy of .*$", rep, t, flags=re.M)
        if t2 != t:
            trs.write_text(t2)


def check_packages(r):
    """Allocation part of the B2 check (packages.yaml only; runs before any TRS exists)."""
    errs = []
    pk = packages(r)
    if not pk or not isinstance(pk.get("packages"), list):
        return ["10-teams/packages.yaml missing or without a `packages` list"]
    ucd = uc_tools.parse(r.uc_file)
    uc_sys = [b["id"] for b in ucd["blocks"] if b["kind"] == "SYS"]
    owners = uc_tools.stack_owners(ucd)            # v0.19.23: the team must be on the ECU's stack (was CHK-12)
    ecu_cat = uc_tools.ecu_catalog()
    seen = {}
    for p in pk["packages"]:
        for k in ("key", "ecu", "team", "trs", "repo", "sys", "owned_paths"):
            if k not in p:
                errs.append(f"package {p.get('key', '?')}: missing `{k}`")
        for s in p.get("sys", []):      # v0.19.23: a SYS may go to several teams (each derives its own SWR)
            seen.setdefault(s, p.get("key"))
        t = str(p.get("team", ""))
        if t not in uc_tools.TEAMS and t not in uc_tools.APP_TEAMS:
            errs.append(f"{p.get('key')}: unknown Responsible team `{t}` (app team sw-app-… or platform team)")
        elif owners.get(p.get("ecu")) and t not in owners[p.get("ecu")] and (
                t in uc_tools.TEAMS or any(x in uc_tools.APP_TEAMS for x in owners[p.get("ecu")])):
            errs.append(f"{p.get('key')}: team {t} is not on the stack of ECU {p.get('ecu')} in UC §11.3 (its teams: "
                        f"{', '.join(sorted(owners[p.get('ecu')]))})")
        cat = ecu_cat.get(p.get("ecu"))      # v0.19.25: the ECU catalogue (config.yaml liverun.ecu_runtime.<ecu>.teams)
        if cat and t not in cat:
            errs.append(f"{p.get('key')}: team {t} is not a team of ECU {p.get('ecu')} in the ECU catalogue (its teams: "
                        f"{', '.join(sorted(cat))})")
        if module_check(p, r.req) is False and not p.get("module_free"):   # v0.20.5: no crew for a module the repo lacks
            errs.append(f"{p.get('key')}: team {t} works on S-CORE module(s) "
                        f"{', '.join(module_src.team_cfg(t).get('modules', []))}, but repo {p.get('repo')} ({BASE_BRANCH}) "
                        "uses none of them: give these SYS to the team that owns the touched files, or add "
                        "`module_free: \"<reason>\"` to the package (a crew costs ~12 sessions, REQ-001 SCORE-LCM)")
        if not p.get("sys"):
            errs.append(f"{p.get('key')}: no SYS allocated: allocate one or delete the package")
        if p.get("in_stage") and (str(p.get("repo", "TODO")).startswith("TODO") or not p.get("owned_paths")):
            errs.append(f"{p.get('key')}: in-stage package needs `repo` and `owned_paths`")
    errs += [f"{s} of the UC is not allocated to any package" for s in uc_sys if s not in seen]
    if pk.get("unallocated"):
        errs.append("remove the `unallocated` key once every SYS is in a package")
    errs += [f"{s} is allocated but does not exist in the UC" for s in seen if s not in uc_sys]
    stage = [p for p in pk["packages"] if p.get("in_stage")]
    limit = {"S0": 1}.get(pk.get("stage", CFG.get("stage")), 99)
    if not stage:
        errs.append("no package has in_stage: true")
    if len(stage) > limit:
        errs.append(f"stage {pk.get('stage')} allows {limit} package(s), {len(stage)} are in_stage")
    if pk.get("stage", CFG.get("stage")) == "S0":
        for p in stage:
            if len(p.get("sys", [])) > S0_MAX_SYS:
                errs.append(f"{p.get('key')}: {len(p['sys'])} SYS in the S0 package, at most {S0_MAX_SYS}: keep the thinnest "
                            f"end-to-end slice here and move the rest to a deferred package `{p.get('key')}#S1` (same ecu, "
                            "team, repo, harness and owned_paths; stage: S1; in_stage: false; own trs path)")
    if not (r.ws / "10-teams" / "interface-contract.yaml").exists():
        errs.append("10-teams/interface-contract.yaml missing")
    try:                                   # v0.19 certified platforms: enforced only for requests with pins
        import nivi_platform
        errs += nivi_platform.check(r.req)
    except Exception as e:                 # noqa: BLE001 — a registry problem must not hide the allocation errors
        errs.append(f"platform check could not run: {e}")
    return errs


def check_architecture(r):
    """Scripted gate before the reviewer (design §3.1 B2 exit check). Returns a list of errors."""
    errs = []
    pk = packages(r)
    if not pk or not isinstance(pk.get("packages"), list):
        return ["10-teams/packages.yaml missing or without a `packages` list"]
    uc = uc_tools.parse(r.uc_file)
    uc_sys = [b["id"] for b in uc["blocks"] if b["kind"] == "SYS"]
    seen, swr_ids = {}, {}
    for p in pk["packages"]:
        for k in ("key", "ecu", "team", "trs", "repo", "sys", "owned_paths"):
            if k not in p:
                errs.append(f"package {p.get('key', '?')}: missing `{k}`")
        for s in p.get("sys", []):
            seen.setdefault(s, p.get("key"))
    for s in uc_sys:
        if s not in seen:
            errs.append(f"{s} of the UC is not allocated to any package")
    for s in seen:
        if s not in uc_sys:
            errs.append(f"{s} is allocated but does not exist in the UC")
    stage = in_stage(r) if not errs else []
    limit = {"S0": 1}.get(pk.get("stage", CFG.get("stage")), 99)
    if not stage and not errs:
        errs.append("no package has in_stage: true")
    if len(stage) > limit:
        errs.append(f"stage {pk.get('stage')} allows {limit} package(s), {len(stage)} are in_stage")
    for p in stage:
        trs = r.ws / p["trs"]
        if not trs.exists():
            errs.append(f"{p['key']}: TRS {p['trs']} missing")
            continue
        doc = uc_tools.parse(trs)
        res = uc_tools.lint(doc)
        for b, probs in res:
            for sev, rule, msg in probs:
                if sev == "error":
                    errs.append(f"{trs.name} {b['id'] if b else ''} {rule}: {msg}")
        swrs = [b for b in doc["blocks"] if b["kind"] == "SWR"]
        for b in swrs:
            if strip(b["attrs"].get("Team", "")) not in ("", p["team"]):
                errs.append(f"{trs.name} {b['id']}: Responsible team {strip(b['attrs'].get('Team', ''))} is not the "
                            f"package team {p['team']}")
            if strip(b["attrs"].get("ECU", "")) not in ("", p["ecu"]):
                errs.append(f"{trs.name} {b['id']}: ECU {strip(b['attrs'].get('ECU', ''))} is not the package ECU {p['ecu']}")
            if b["id"] in swr_ids:
                errs.append(f"{b['id']} defined twice ({swr_ids[b['id']]}, {trs.name})")
            swr_ids[b["id"]] = trs.name
        for s in p["sys"]:
            if not any(re.search(rf"\b{s}\b", b["attrs"].get("Parent", "")) for b in swrs):
                errs.append(f"{p['key']}: {s} has no derived SWR (Parent) in {trs.name}")
        if "NIVI:SWR-PENDING" in trs.read_text():
            errs.append(f"{p['key']}: {trs.name} still has the NIVI:SWR-PENDING marker (§5 not written)")
        if not (r.root / p["repo"]).exists():
            errs.append(f"{p['key']}: try-out clone {r.root / p['repo']} missing (A6 plan)")
        h = harness_of(r, p)
        if not h or not h.exists():
            errs.append(f"{p['key']}: no harness for repo {p['repo']} (factory harness/ or package `harness`)")
    if not (r.ws / "10-teams" / "interface-contract.yaml").exists():
        errs.append("10-teams/interface-contract.yaml missing")
    return errs


# ───────────────────────────── briefs and handoffs (context engineering, design §18.1)
# Every LLM node starts from a script-built brief (small, high-signal, with path:line pointers) and the
# previous handoff, instead of exploring the UC, the TRS and the clone on its own.

BRIEF_LIMIT = 14000          # characters per code-excerpt section
ID_KEYS = ("zenoh_key", "zenoh", "key", "service_id", "event_id", "event_group", "can_id")


def uc_index(r):
    """One line per block of the UC with its line number: the agent opens only what it needs."""
    doc = uc_tools.parse(r.uc_file)
    rows = [f"| {b['id']} | {b['line']} | {b['subsection'] or b['section']} | {strip(b['attrs'].get('ECU', b['attrs'].get('Producer', '')))} | "
            f"{strip(b['attrs'].get('Team', ''))} | {b['title'][:70]} |" for b in doc["blocks"]]
    secs = []
    for i, ln in enumerate(r.uc_file.read_text().splitlines(), 1):
        if uc_tools.SECTION_RE.match(ln) or uc_tools.SUBSECTION_RE.match(ln):
            secs.append(f"{i}: {ln.strip('# ').strip()}")
    return ("**UC section map** (`line: section`):\n" + " · ".join(secs) +
            "\n\n**UC blocks** (open with Read offset=<line> limit=~25):\n\n| ID | Line | § | ECU / producer | SIT (Sub Implementation Team) | Title |\n|---|---|---|---|---|---|\n"
            + "\n".join(rows))


def strip(v):
    return uc_tools.strip_ticks(str(v)) if v else ""


def sys_blocks(r, ids):
    doc = uc_tools.parse(r.uc_file)
    return "\n\n".join(b["raw"].strip() for b in doc["blocks"] if b["id"] in ids)


def contract_ids(r, p=None):
    """Transport identifiers of the contract entries this package touches (for grep in the clone)."""
    f = r.ws / "10-teams" / "interface-contract.yaml"
    if not f.exists():
        return [], ""
    raw = f.read_text()
    try:
        y = yaml.safe_load(raw)
    except Exception:  # noqa: BLE001
        return [], raw[:6000]
    items = y if isinstance(y, list) else (y.get("signals") or y.get("interfaces") or list(y.values())[0] if isinstance(y, dict) else [])
    items = items if isinstance(items, list) else []
    mine = [i for i in items if isinstance(i, dict) and (p is None or p["key"] in yaml.safe_dump(i))] or items
    ids = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if any(x in str(k).lower() for x in ID_KEYS) and isinstance(v, (str, int)) and len(str(v)) > 2:
                    ids.add(str(v))
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(mine)
    return sorted(ids), yaml.safe_dump(mine, sort_keys=False, allow_unicode=True)[:8000]


def code_excerpts(clone, ids, paths):
    """file:line hits of the contract IDs in the owned paths, with 2 lines of context."""
    out, size = [], 0
    for i in ids:
        g = sh(["git", "-C", str(clone), "grep", "-n", "-F", "-C", "2", "--", i, *paths])
        if g.stdout:
            chunk = f"\n`{i}`:\n```\n{g.stdout[:2500]}\n```"
            if size + len(chunk) > BRIEF_LIMIT:
                out.append(f"\n(more hits for other IDs omitted: `git grep -n <id>`)")
                break
            out.append(chunk)
            size += len(chunk)
    return "".join(out) or "\n(no existing code mentions the contract IDs: the change is new code / config)"


def owned_files(clone, paths):
    files = git(clone, "ls-files", "--", *paths, check=False).splitlines()
    return "\n".join(f"- {f}" for f in files[:80]) + (f"\n- … {len(files) - 80} more" if len(files) > 80 else "")


def handoff_of(r, p=None):
    f = (team_dir(r, p) if p else r.ws / "10-teams") / "handoff.md"
    return f, (f.read_text()[-5000:] if f.exists() else "(none yet)")


def facts_of(r):
    """Shared facts of the feature: one line per verified fact, appended by any role, read by every later session."""
    f = r.ws / "10-teams" / "shared" / "facts.md"
    return f, (f.read_text()[-4000:] if f.exists() else "")


CARD_FILES, CARD_API, CARD_TESTS = 30, 3000, 1500   # v0.13 brief diet (was 120, 7000, 2500): the brief is re-read every turn
DECL = {".h": r"^\s*(class|struct|enum|namespace|using|template)\b|^[^/#*\s].*\)\s*(const)?\s*(noexcept)?\s*(override)?\s*(=\s*\w+)?;\s*$|^\s+[\w:<>,*& ~]+\(.*\)\s*(const)?\s*(noexcept)?\s*(override)?\s*(=\s*\w+)?;\s*$",
        ".py": r"^\s*(class|def|async def)\s", ".kt": r"^\s*(\w+\s+)*(fun|class|interface|object)\s",
        ".java": r"^\s*(public|protected)\s.*[({]\s*$", ".rs": r"^\s*pub\s+(fn|struct|enum|trait|mod)\b"}
DECL[".hpp"] = DECL[".h"]
TESTS_RE = r"\b(TEST(?:_F|_P)?\s*\([^)]*\)|def test_\w+|fun `?[\w ]+`?\s*\(\)|@Test)"


def repo_card(r, p, c, hy):
    """Map of the package's corner of the repo, generated once by script (§21.4): build / test commands, build targets,
    declared API and existing tests. Saves the builder and test writer their exploration turns."""
    paths = [*p["owned_paths"], *hy.get("source_paths", []), *hy.get("test_paths", []),
             *[k for k in hy.get("knowledge", []) if not k.startswith("~")]]
    files = sorted(set(git(c, "ls-files", "--", *paths, check=False).splitlines()
                       + git(c, "ls-files", "--others", "--exclude-standard", "--", *paths, check=False).splitlines()))
    # build files next to the owned paths count too (the new module usually lives beside an existing one)
    near = {str(Path(x).parent if not x.endswith("/") else Path(x).parent) for x in p["owned_paths"]}
    files += [x for x in git(c, "ls-files", "--", *[f"{d}/BUILD*" for d in near] + [f"{d}/CMakeLists.txt" for d in near],
                             check=False).splitlines() if x not in files]
    rows, targets, api, tests = [], [], [], []
    for x in files[:400]:
        fp = c / x
        if not fp.is_file() or fp.stat().st_size > 400_000:
            continue
        try:
            t = fp.read_text(errors="replace")
        except OSError:
            continue
        rows.append(f"- `{x}` · {t.count(chr(10))} lines")
        name = fp.name
        if name.startswith("BUILD") or name.endswith(".bzl"):
            targets += [f"- `{x}`: {k} `{v}`" for k, v in re.findall(r'^(\w+)\((?:\s|\n)*name\s*=\s*"([^"]+)"', t, re.M)]
        elif name == "CMakeLists.txt":
            targets += [f"- `{x}`: add_{k} `{v}`" for k, v in re.findall(r"add_(executable|library|test)\(\s*(?:NAME\s+)?([\w.-]+)", t)]
        tn = re.findall(TESTS_RE, t)
        if tn and re.search(r"test", x, re.I):
            tests.append(f"- `{x}`: " + ", ".join(dict.fromkeys(re.sub(r"\s+", " ", n) for n in tn))[:400])
        elif fp.suffix in DECL:
            d = [f"{i}: {l.strip()}" for i, l in enumerate(t.splitlines(), 1) if re.search(DECL[fp.suffix], l)
                 and not l.lstrip().startswith(("return", "//", "#", "*", "if", "else", "for", "while"))]
            if d:
                api.append(f"`{x}`\n```\n" + "\n".join(d[:60]) + "\n```")
    sha = git(c, "rev-parse", "--short", "HEAD", check=False)
    build = hy.get("build", {})
    txt = "\n".join([
        f"# Repo card: {p['key']}", "", f"Generated {now()} from `{c}` @ {sha} by the orchestrator, regenerated for every brief. "
        "Use it instead of exploring the repo; open a file only at the lines you need.", "",
        "## Build and test", f"- language {hy.get('language')} · build context `{build.get('context')}` · dockerfile "
        f"`{build.get('dockerfile')}`", f"- test command (in the image): `{hy.get('test', {}).get('cmd')}`",
        f"- run both: `{harness_cmd(r, p, quick=True)}` (full logs go to files; you see the verdict and the last lines)" + (f" · quick level: `{(hy.get('quick') or {}).get('cmd') if isinstance(hy.get('quick'), dict) else hy.get('quick')}`" if hy.get('quick') else ""),
        f"- source paths {hy.get('source_paths')} · test paths {hy.get('test_paths')} · owned paths {p['owned_paths']}", "",
        "## Build targets", *(targets[:60] or ["(none found)"]), "",
        "## Existing tests", *(("\n".join(tests))[:CARD_TESTS].splitlines() or ["(none yet)"]), "",
        "## Declared API (file:line)", ("\n\n".join(api))[:CARD_API] or "(no declarations found)", "",
        "## Files", *rows[:CARD_FILES], *([f"- … {len(rows) - CARD_FILES} more"] if len(rows) > CARD_FILES else [])])
    return txt


def write_brief(r, name, sections):
    d = r.dir / "briefs"
    d.mkdir(exist_ok=True)
    f = d / f"{r.st['visits'] + 1:03d}-{name}.md"
    f.write_text(f"# Brief: {name}\n\nGenerated by the orchestrator {now()}. Read this first; open other files only at the "
                 "path:line given here (Read with offset/limit, Grep -n), never whole large files.\n\n"
                 + "\n\n".join(f"## {h}\n\n{b}" for h, b in sections if b) + "\n")
    return f


SIGNAL_CATALOG = nivi_paths.SIGNAL_CATALOG_MD


def catalog_md():
    """X-Verse signal catalog table (message_map.xlsx + bridge configs): all signals and used / free IDs."""
    if not SIGNAL_CATALOG.exists():
        return ""
    return SIGNAL_CATALOG.read_text().split("---\n", 2)[-1][:9000]


def crew_trs(path):
    """The TRS without §4 (read-only SYS copies): crews work from the SWRs, which name their Parent."""
    t = path.read_text()
    m = re.search(r"^## 4\..*?(?=^## 5\.)", t, re.M | re.S)
    if m:
        t = t[:m.start()] + f"## 4. Allocated system requirements\n(omitted here: read `{path}` §4 only if an SWR is unclear)\n\n" + t[m.end():]
    return t if len(t) <= 45000 else t[:45000] + f"\n\n(truncated: Read {path} for the rest)"


def swr_index(path):
    """One line per SWR (ID · Parent · Verification · title) plus the TRS §6 / §9 tables: what a crew needs on every turn.
    The full SWR text is one command away (uc_tools.py blocks)."""
    try:
        doc = uc_tools.parse(path)
    except Exception:  # noqa: BLE001
        return crew_trs(path)
    rows = [f"- {b['id']} · parent {strip(b['attrs'].get('Parent', ''))} · {strip(b['attrs'].get('Verification', ''))[:40]} · "
            f"{b['title'][:70]}" for b in doc["blocks"] if b["kind"] == "SWR"]   # v0.13: 40/70 chars (was 80/90)
    t = path.read_text()
    keep = [m.group(0).strip() for m in re.finditer(r"^## (6|9)\..*?(?=^## \d+\.|\Z)", t, re.M | re.S)]
    return (f"Full text of any SWR: `{SCRIPTS / 'uc_tools.py'} blocks {path} SWR-nn [SWR-mm ...]`\n\n"
            + "\n".join(rows) + "\n\n" + "\n\n".join(k if len(k) <= 1800 else k[:1800] + f"\n… (rest: TRS `{path}` §{k[3]})"
                                                    for k in keep))


def code_hits(clone, ids, paths):
    """file:line of the contract IDs in the owned paths, no code lines (the agent opens what it needs)."""
    out = []
    for i in ids:
        g = sh(["git", "-C", str(clone), "grep", "-n", "-F", "--", i, *paths])
        locs = [":".join(x.split(":")[:2]) for x in g.stdout.splitlines()]
        if locs:
            out.append(f"- `{i}`: " + ", ".join(locs[:4]) + (f" (+{len(locs) - 4})" if len(locs) > 4 else ""))
    return "\n".join(out) or "(no existing code mentions the contract IDs: the change is new code / config)"


SKILLS = HOME / "skills"


# v0.13: read-only commands every role may run without approval (16 % of all tool calls in REQ-001 were refused,
# each refusal a wasted turn); writes still go through Edit/Write and the guard hook
READ_ONLY_BASH = ["Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)", "Bash(grep:*)", "Bash(sed -n:*)",
                  "Bash(sort:*)", "Bash(diff:*)", "Bash(git branch:*)", "Bash(git rev-parse:*)", "Bash(git ls-files:*)",
                  "Bash(git grep:*)", "Bash(pwd)"]
TEST_ROLES = ("test-writer",)          # v0.13: test-design only where tests are written (token budget)
SKILL_ROLES = ("builder", "test-writer")   # stack skills only for the roles that write code or tests
SKILL_BUDGET = 2600                        # chars of one skill in a brief; the rest is a Read pointer


def _imports(c, mods):
    """True if a few top-level Python files of the repo import one of mods (cheap: depth <= 2, at most 40 files)."""
    rx = re.compile(r"^\s*(import|from)\s+(" + "|".join(mods) + r")\b", re.M)
    for f in [*c.glob("*.py"), *c.glob("*/*.py"), *c.glob("*/*/*.py")][:40]:
        try:
            if rx.search(f.read_text(errors="replace")[:20000]):
                return True
        except OSError:
            pass
    return False


def skills_of(c, role=None):
    """Expert skills that apply to a repo (v0.12, §21.12) and role (v0.13): {name: SKILL.md}. Detection is by build
    files, no LLM: android (Gradle + AndroidManifest), score-cpp (MODULE.bazel + score/), xcom-bridge
    (config/mapping.json), python-zenoh (Python importing zenoh or carla), xdl-studio (XDL files or the Studio repo,
    v0.20); test-design for the test roles on any repo."""
    out = {}
    if any((c / x).exists() for x in ("settings.gradle.kts", "settings.gradle")) and \
            any(c.glob("*/src/main/AndroidManifest.xml")):
        out["android"] = SKILLS / "android" / "SKILL.md"
    if any(c.glob("MODULE.bazel")) or any(c.glob("*/MODULE.bazel")):
        if any(c.glob("score")) or any(c.glob("*/score")):
            out["score-cpp"] = SKILLS / "score-cpp" / "SKILL.md"
    if any(c.glob("config/mapping.json")) or any(c.glob("*/config/mapping.json")):
        out["xcom-bridge"] = SKILLS / "xcom-bridge" / "SKILL.md"
    if not out and _imports(c, ("zenoh", "carla")):
        out["python-zenoh"] = SKILLS / "python-zenoh" / "SKILL.md"
    if (c / "services" / "studio-api").is_dir() or \
            any(g for p in ("*.xdl.yaml", "*/*.xdl.yaml", "xdl/**/*.xdl.yaml") for g in c.glob(p)):
        out["xdl-studio"] = SKILLS / "xdl-studio" / "SKILL.md"
    if (c / "services" / "studio-api").is_dir() or (c / "src" / "xverse_xdl").is_dir():
        out["xverse-upstream"] = SKILLS / "xverse-upstream" / "SKILL.md"     # v0.20: the repo's own rules
    if role in TEST_ROLES:
        out["test-design"] = SKILLS / "test-design" / "SKILL.md"
    return {k: v for k, v in out.items() if v.exists()}


def skill_cut(f):
    """One skill for a brief (frontmatter stripped), cut at a section boundary within SKILL_BUDGET chars; the cut
    sections are named with a Read pointer (offset into SKILL.md)."""
    raw = f.read_text()
    fm = re.match(r"\A---\n.*?\n---\n", raw, re.S)
    skip = raw[:fm.end()].count("\n") if fm else 0
    body = raw[fm.end():] if fm else raw
    if len(body) <= SKILL_BUDGET:
        return body.strip()
    cut = body.rfind("\n## ", 0, SKILL_BUDGET)
    cut = cut if cut > 0 else SKILL_BUDGET
    rest = re.findall(r"^## (.+)$", body[cut:], re.M)
    line = skip + body[:cut].count("\n") + 2
    return (body[:cut].strip() + f"\n\n(More in this skill: {'; '.join(rest)} → `Read {f} offset={line}` when the task "
            "touches it.)")


def skill_section(c, role=None):
    """Brief section: the core rules of each applicable skill, only for the roles that write code or tests (v0.13
    token budget); references are opened on demand."""
    if role not in SKILL_ROLES:
        return []
    sk = skills_of(c, role)
    if not sk:
        return []
    body = "\n\n".join(skill_cut(f) for f in sk.values())
    return [(f"Expert skill: {', '.join(sk)} (apply these rules; references under {SKILLS})", body)]


MODULE_ROLES = ("builder", "test-writer", "code-reviewer", "config-crew")   # v0.20.5


def module_refs(r, p):
    """v0.20.5: the team's S-CORE module sources at the commit the package's clone pins (module_src.py); [] if none."""
    try:
        return module_src.refs(clone_of(r, p), str(p.get("team", "")))
    except Exception as e:  # noqa: BLE001 — a fetch problem must not stop a crew
        r.log(f"module sources for {p.get('key')}: {e}")
        return []


def module_dirs(r, p):
    return [Path(x["dir"]) for x in module_refs(r, p) if x["dir"]]


def module_section(r, p, role):
    """Brief section: where the module's working examples and sources are (a few lines; the crews copy patterns from
    the examples instead of rediscovering the API: A/B 2026-11-11, docs/ab-newapp-20261111)."""
    rs = module_refs(r, p) if role in MODULE_ROLES else []
    if not rs:
        return []
    return [("Module sources (read-only, the version this repo builds): copy patterns from the working examples "
             "before reading docs", "\n".join(module_src.brief_lines(rs)))]


def ecu_references(ecu):
    """v0.21 pointer-first ECU knowledge (config liverun.ecu_runtime.<ecu>.references / .gotchas): the working code to
    copy from and the known traps, each pointing where it is solved. v0.22: references are factory-internal
    (`path` relative to the factory, normally knowledge/platforms/<name>/...), so every machine gets the same result."""
    e = ((CFG.get("liverun") or {}).get("ecu_runtime") or {}).get(ecu) or {}
    # 0.31.1 (REQ-002 v1.1 crash): a harvested catalogue entry may list references as plain path strings
    items = [x if isinstance(x, dict) else {"path": str(x)} for x in e.get("references") or []]
    refs = [(HOME / x["path"], x.get("what", "")) for x in items if x.get("path") and (HOME / x["path"]).exists()]
    return refs, list(e.get("gotchas") or [])


def reference_dirs(ecus):
    return [d for ecu in dict.fromkeys(ecus) for d, _ in ecu_references(ecu)[0]]


def po_reference_section(r, role):
    """v0.22: the PO's reference folders of this request (settings --reference): read-only input to learn from."""
    refs = settings_of(r.req)["references"]
    if not refs or role not in MODULE_ROLES + ("sw-architect",):
        return []
    return [("PO reference folders (read-only input: learn from them, copy what works into the deliverable; the "
             "deliverable must not depend on them; the harvest distils them into factory knowledge)",
             "\n".join(f"- `{x}`" for x in refs))]


def reference_section(ecus, role):
    out = []
    for ecu in dict.fromkeys(ecus):
        refs, traps = ecu_references(ecu) if role in MODULE_ROLES + ("sw-architect",) else ([], [])
        if refs or traps:
            body = "\n".join(f"- `{d}`: {w}" for d, w in refs)
            if traps:
                body += "\n\nKnown traps (each says where it is solved):\n" + "\n".join(f"- {t}" for t in traps)
            out.append((f"ECU {ecu}: working references (read-only; copy from them before reading docs)", body))
    return out


def source_root(req):
    """v0.22: where a request's repos come from: the autoverse checkout (default) or the vNext workspace (its pinned
    `autoverse` tree plus `xverse-studio` / `xverse-platform`), and the base to branch from (base_branch, or HEAD =
    the pinned commit each workspace repo is on)."""
    if settings_of(req)["source"] == "vnext":
        return nivi_paths.VNEXT_WS / "autoverse", "HEAD"
    return AUTOVERSE, BASE_BRANCH


def module_check(p, req=None):
    """v0.20.5 B2: False when the package's team maps to S-CORE modules and its repo (base branch) uses none of them
    and no owned path carries the team's marker; True/None otherwise. v0.22: the request's clone source."""
    repo = str(p.get("repo", ""))
    if not repo or repo.startswith("TODO"):
        return None
    root, base = source_root(req) if req else (AUTOVERSE, BASE_BRANCH)
    d = root if repo == "autoverse-root" else (root.parent / repo if repo in ("xverse-studio", "xverse-platform")
                                              and root != AUTOVERSE else root / repo)
    if not d.exists():
        return None
    return module_src.uses(d, base, str(p.get("team", "")), p.get("owned_paths") or [])


XVBENCH = SCRIPTS / "xvbench.py"
XVBENCH_BASH = [f"Bash({XVBENCH}:*)", f"Bash({SCRIPTS / 'criteria.py'}:*)", f"Bash({SCRIPTS / 'traces.py'} list:*)",
                f"Bash({SCRIPTS / 'traces.py'} replay:*)", f"Bash({SCRIPTS / 'traces.py'} path:*)",
                f"Bash({SCRIPTS / 'testlint.py'}:*)"]   # v0.19: criteria judge, trace library, test lint   # v0.17: read-only live X-Verse bench for the crews (never changes the stack)
ECU_BENCH_SKILL = SKILLS / "xverse-ecu-bench" / "SKILL.md"


def ecu_on_xverse(p):
    """The package's ECU runs in the X-Verse stack (config.yaml liverun.ecu_runtime lists its containers)."""
    return bool(((CFG.get("liverun") or {}).get("ecu_runtime", {}).get(p.get("ecu", ""), {}) or {}).get("containers"))


def bench_samples(p, refresh=False):
    """v0.17: cached real evidence of the package's ECU (xvbench.py samples, scripts only); returns the path or None."""
    if not ecu_on_xverse(p):
        return None
    f = HOME / "cache" / "bench-samples" / f"{p['ecu']}.md"
    if refresh or not f.exists():
        try:
            sh([str(XVBENCH), "samples", p["ecu"]] + (["--refresh"] if refresh else []), timeout=300)
        except subprocess.TimeoutExpired:
            pass
    return f if f.exists() else None


def ecu_bench_section(r, p, role):
    """v0.17 (constitution v1.5 rule 3b): test writers and builders of an ECU that runs in X-Verse get the ECU-bench
    skill core and the path of the real samples, so they look at the stack instead of guessing (PR-003)."""
    if role not in ("test-writer", "builder") or not live_bench_mode() or not ecu_on_xverse(p) \
            or not ECU_BENCH_SKILL.exists():
        return []
    smp = bench_samples(p)
    return [(f"ECU tests on the live X-Verse (skill xverse-ecu-bench, v0.17)",
             f"- tool: `{XVBENCH} status|samples {p['ecu']}|logs <svc> --grep RE|sniff {p['ecu']}|try <test file> --clone "
             f"{clone_of(r, p)}` (read-only)\n- real samples of `{p['ecu']}`: "
             + (f"`Read {smp}`" if smp else "none cached yet: run `xvbench.py samples " + p["ecu"] + "`") + "\n"
             + ("- **Definition of done (v0.18):** if a test reads the sniffer, run `sniff " + p["ecu"] + " --seconds 5 "
                "--jsonl <file>` once and parse the real fields; before you say done, run `try <file>` on every "
                "read-only `*/container/*` test you wrote or changed and paste its verdict line into the handoff. A FAIL "
                "on behaviour the code does not have yet is fine; a crash, a wrong field or a NOT RUN caused by the test "
                "itself is not done.\n" if role == "test-writer" else "")
             + trace_lines(r, role)
             + "\n" + skill_cut(ECU_BENCH_SKILL))]


def trace_lines(r, role):
    """v0.19 trace-first: the feature's real recordings and the static test lint, in the brief."""
    lib = r.ws / "40-traces" / "INDEX.md"
    out = ""
    if lib.exists():
        out += (f"- **real traces of this feature** (v0.19): `Read {lib}`; each folder has `zenoh.jsonl.gz` "
                "({t, k, v} per line). Assert on these real values (keys, enum codes, rates); judge the UC criteria "
                f"offline with `{SCRIPTS / 'criteria.py'} judge {r.uc_file} --run <trace folder>`.\n")
    if role == "test-writer":
        out += (f"- **static test lint** (v0.19) runs on your files before any review: `{SCRIPTS / 'testlint.py'} "
                "--clone <clone> --stage tests --ecu <ECU> --files <your test files>` (TL-01 tool not built, TL-02/03 "
                "guessed or wrong-case log text, TL-05 capture without stimulus, TL-06 invented key …). Run it before "
                "you say done.\n")
    return out


def ecu_verification_rule():
    """v0.17 (PR-003): the Verification of an ECU-level SWR must name evidence that exists on the live X-Verse."""
    if not live_bench_mode() or not ECU_BENCH_SKILL.exists():
        return []
    txt = ECU_BENCH_SKILL.read_text()
    i = txt.find("## 4.")
    sec = txt[i:].strip() if i >= 0 else ""
    smp = sorted((HOME / "cache" / "bench-samples").glob("*.md"))
    return [("Verification of ECU-level SWRs on the live X-Verse (v0.17)",
             sec + "\n- real samples per ECU (wire + logs): " + (", ".join(f"`{x}`" for x in smp) or
                                                                  f"`{XVBENCH} samples <ECU>`"))]


def package_brief(r, p, role, extra=()):
    """Lean brief (v0.7.1, §21.7): the brief stays in context for every turn, so it holds only what the role needs on
    most turns; the full TRS, contract YAML, code excerpts and facts go to <brief>.ref.md, opened by section on demand,
    and the feature journal is queried with notes.py."""
    c, h = clone_of(r, p), harness_of(r, p)
    hy = yaml.safe_load(h.read_text())
    ids, contract = contract_ids(r, p)
    hf, ho = handoff_of(r, p)
    trs = r.ws / p["trs"]
    card = team_dir(r, p) / "repo-card.md"   # regenerated per brief (milliseconds), so it follows the work in progress
    card.parent.mkdir(parents=True, exist_ok=True)
    card.write_text(repo_card(r, p, c, hy) + "\n")
    ff, facts = facts_of(r)
    d = r.dir / "briefs"
    d.mkdir(exist_ok=True)
    reff = d / f"{r.st['visits'] + 1:03d}-{role}-{tag_of(p)}.ref.md"
    refs = [("TRS full text (without §4)", crew_trs(trs)), ("Contract entries (YAML)", f"```yaml\n{contract}\n```"),
            ("Code excerpts of the contract IDs", code_excerpts(c, ids, p["owned_paths"] + hy.get("test_paths", []))),
            ("Shared facts (full)", facts or "(none yet)")]
    body, idx, line = f"# Reference for brief {reff.stem[:-4]} (open one section at a time)\n\n", [], 3
    for hd, txt in refs:
        idx.append(f"- {hd}: `Read {reff} offset={line} limit={txt.count(chr(10)) + 3}`")
        chunk = f"## {hd}\n\n{txt}\n\n"
        body += chunk
        line += chunk.count("\n")
    reff.write_text(body)
    recent = [ln for ln in facts.splitlines() if ln.startswith("- ")][-4:]   # v0.13: 4 (was 8); notes.py q for more
    nq = f"{SCRIPTS / 'notes.py'} q --ws {r.ws}"
    return write_brief(r, f"{role}-{tag_of(p)}", [
        ("Package", f"- key `{p['key']}` · team {p['team']} · language {hy.get('language')}\n- clone `{c}` · "
                    f"owned paths {p['owned_paths']} · test paths {hy.get('test_paths')}\n- TRS `{trs}` · contract "
                    f"`{r.ws / '10-teams/interface-contract.yaml'}`\n- harness `{harness_cmd(r, p, quick=True)}`"),
        ("Software requirements (index)", swr_index(trs)),
        ("Contract IDs of this package", ", ".join(f"`{i}`" for i in ids) or "(none)"),
        ("Where they appear in the owned code", code_hits(c, ids, p["owned_paths"] + hy.get("test_paths", []))),
        (f"Repo card ({card})", card.read_text()),
        ("Journal (query it instead of searching)", f"- ask: `{nq} <words>` → matching facts, team lessons and handoff "
         f"lines with path:line\n- record a verified, reusable fact: `{SCRIPTS / 'notes.py'} add --ws {r.ws} --role {role} "
         f"\"<fact>\"`\n- latest facts:\n" + ("\n".join("  " + x[:160] for x in recent) or "  (none yet)")),
        ("Reference (open only the section you need)", "\n".join(idx)),
        (f"Previous handoff ({hf})", ho if len(ho) <= 2500 else ho[:2500] + f"\n… (rest: Read `{hf}` offset="
                                                                          f"{ho[:2500].count(chr(10)) + 1})"),
        *skill_section(c, role),
        *module_section(r, p, role),
        *reference_section([p.get("ecu", "")], role),
        *po_reference_section(r, role),
        *ecu_bench_section(r, p, role),
        *extra])


HANDOFF_RULE = ("\n\nWhen you finish, overwrite `{f}` with your handoff for the next role (max ~60 lines): what you did, "
                "files and line ranges changed, decisions and why, open issues. Then the NIVI-RESULT line.")


# ───────────────────────────── steps

def step_prep(r):
    rs = r.request
    if not any(a.get("gate") == "H1" for a in rs.get("approvals", [])):
        raise RuntimeError(f"{r.req} has no H1 approval; Phase B starts only after H1")
    specs = r.ws.parent
    tags = git(specs, "tag", "--list", "BL-REQ-*").split()
    if not tags:
        raise RuntimeError("no BL-REQ-* baseline tag in the specs repo")
    r.st["baseline_req"] = tags[-1]
    if git(specs, "status", "--porcelain", "--", r.uc_file.name, check=False):
        raise RuntimeError("the UC changed after H1; run a CHANGE through /nivi first")
    for d in ("10-teams/reviews", "20-ecu-integration/runs", "30-system-verification/runs",
              "30-system-verification/demo", "90-traceability/generated"):
        (r.ws / d).mkdir(parents=True, exist_ok=True)
    guard(r)
    return DONE


def guard(r):
    snap = r.root / ".factory" / "golden-snapshot.txt"
    p = sh([str(SCRIPTS / "golden-guard.sh"), "check", str(snap)])
    r.log(p.stdout.strip().splitlines()[-1] if p.stdout.strip() else p.stderr.strip())
    if p.returncode:
        raise RuntimeError("GOLDEN GUARD FAIL:\n" + p.stdout + p.stderr)


# ── B2 split (design §21): script seeds what is mechanical, one Opus session decides the architecture,
# one session per in-stage package writes its SWRs. Out-of-stage packages get an allocation only.

def key_team(key):
    """Team of a package key: `<ecu>/<team>` (v0.19.22+) or the old `<ecu>/<IT>/<ITD>/<SIT>` (…/NA = app, ITD)."""
    k = key.split("/")
    return k[-2] if k[-1] == "NA" and len(k) > 2 else k[-1]


def legacy_team(b):
    """The team an old UC (before v0.19.23) wrote on a SYS, if any."""
    a = b["attrs"]
    for k in ("SIT (Sub Implementation Team)", "SIT", "Sub-ART"):
        t = strip(a.get(k, ""))
        if t in uc_tools.TEAMS or t in uc_tools.APP_TEAMS:
            return t
    return ""


def seed_packages(r):
    """Draft packages.yaml, if none exists (v0.19.23): one package per ECU × team on that ECU's stack (UC §11.3),
    key `<ecu>/<team>`. The UC gives every SYS only its ECU, so the SYS lists start empty and every SYS is listed under
    `unallocated`: the SW architect allocates each SYS to the package(s) of the team(s) that implement it (several
    teams = one SWR each), adds a package for a team the stack table does not list, and deletes packages without SYS.
    Old UCs that still carry a team on the SYS are pre-allocated to it."""
    f = r.ws / "10-teams" / "packages.yaml"
    if f.exists():
        return
    flow = settings_of(r.req)["flow"]
    uc = uc_tools.parse(r.uc_file)
    owners = uc_tools.stack_owners(uc)
    groups, order, unalloc = {}, [], {}

    def pkg(ecu, t):
        key = f"{ecu}/{t}"
        if key not in groups:
            groups[key] = {"key": key, "ecu": ecu, "team": t, "layer": uc_tools.layer_of(t), "sys": []}
            order.append(key)
        return groups[key]
    for b in uc["blocks"]:
        if b["kind"] != "SYS":
            continue
        ecu = strip(b["attrs"].get("ECU", ""))
        for t in sorted(x for x in owners.get(ecu, ()) if x in uc_tools.TEAMS or x in uc_tools.APP_TEAMS):
            pkg(ecu, t)
        t = legacy_team(b)
        if t:
            pkg(ecu, t)["sys"].append(b["id"])
        else:
            unalloc.setdefault(ecu, []).append(b["id"])
    for k in order:
        g = groups[k]
        name = f"TRS-{g['ecu']}-{g['team']}"
        repo, new = plan_repo(r, k)
        g.update({"in_stage": flow == "company", "trs": f"10-teams/{g['ecu']}/{g['team']}/{name}.md", "repo": repo or "TODO",
                  "harness": factory_harness(repo), "owned_paths": []})
        if new:
            g["new_repo"] = True
        g["sys"] = g.pop("sys")
    f.parent.mkdir(parents=True, exist_ok=True)
    body = {"uc": r.uc_file.stem[:6], "uc_version": str(uc["control"].get("Version", "1.0")),
            "flow": flow, "stage": "S2" if flow == "company" else CFG.get("stage", "S0"),
            "packages": [groups[k] for k in order]}
    if unalloc:
        body["unallocated"] = unalloc
    f.write_text("# SEEDED by phaseb.py: one package per ECU × team of the ECU's stack (UC §11.3), key <ecu>/<team>.\n"
                 "# The SW architect allocates every SYS under `unallocated` to the package(s) of the team(s) that implement it\n"
                 "# (a SYS that needs several teams goes to each of them), deletes packages without SYS and the `unallocated`\n"
                 "# key, and sets owned_paths (and repo where it says TODO). repo comes from plan.md (A6), harness from the\n"
                 "# factory harness of that repo.\n"
                 + yaml.safe_dump(body, sort_keys=False, allow_unicode=True, width=120))


def plan_repo(r, key):
    """(repo, new?) of a package from the A6 plan's work-package table (v0.10): the row whose Key cell is `key`."""
    pl = r.ws / "04-readiness" / "plan.md"
    for ln in (pl.read_text().splitlines() if pl.exists() else []):
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 3 and f"`{key}`" in cells[1]:
            last = cells[-1]
            if re.match(r"(root\b|`autoverse`)", last, re.I):      # a path inside the root repo
                return "autoverse-root", False
            new = "new repo" in last.lower()
            found = list(dict.fromkeys(m for m in re.findall(r"`((?:vecu|bridges|core|tools)/[\w.-]+)`", last)
                                       if new or (r.root / m / ".git").exists() or (AUTOVERSE / m / ".git").exists()
                                       or (source_root(r.req)[0] / m / ".git").exists()))
            return (found[0] if len(found) == 1 else None), new     # two repos named: the architect decides
    return None, False


def factory_harness(repo):
    """Path of the factory harness of a repo (harness/<repo with ->.yaml), or None."""
    if not repo:
        return None
    f = HOME / "harness" / f"{repo.replace('/', '-')}.yaml"
    return str(f) if f.exists() else None


FACTORY_FACTS = """- Do not read the factory scripts or the constitution: what you need is here.
- **Every repo already knows how to test itself: start from that.** Before you write, reference or reject a harness for
  a repo, read its own test documentation in the clone: `tests/README*`, the README's test/testing section, CI files
  (`.github/workflows/*`, `.gitlab-ci.yml`), `ctest`/CMake, `justfile`/`Makefile`/`package.json` test targets, and
  scripts such as `run_*test*.sh` or `run_integration*.sh`. Base `test.cmd` and `container_tests` on those existing
  commands, and name the file you took them from. `--network none` still has loopback: a test that runs only on
  127.0.0.1 (its own router, peer and service started by the script) runs inside the image if its binaries are in it.
  Write `harness: null` only after you have read those files and none of them can run the package's tests.
- `harness.yaml` (only for an in-stage repo without a factory harness; a team-specific one goes to
  `10-teams/<ecu>/<team>/harness.yaml` and is referenced as `harness:` in packages.yaml). Keys:
  `repo`, `team`, `language` (cpp17 | python3 | kotlin | shell), `image` (name only; the factory tags it
  xverse-tryout/<feature>/<image>), `build: {context, dockerfile}` (paths relative to the clone, or absolute outside it),
  `test: {cmd}` (runs in the image with --network none; must write JUnit to /out/junit.xml; exit code = verdict),
  `test_paths` (frozen for the builder), `source_paths` (= the package's owned_paths), optional
  `container_tests: {runner, network, services, scripts}` for tests that need a live bench (they run at B13 with env
  OUT, COMPOSE, PROJECT), optional `check: {base, workdir, src, cache, build}` for the fast incremental check.
- `phaseb.py check-arch <REQ>` checks packages.yaml (keys present; every UC SYS in exactly one package, none unknown;
  in-stage packages have a repo and owned_paths; the stage's package limit; v0.20.5: an S-CORE platform team's package
  must be in a repo that uses that team's module (config.yaml team_modules), else move its SYS to the team that owns
  the touched files or add `module_free: "<reason>"`), that interface-contract.yaml exists and,
  once the TRS writers ran, the TRS files (lint, SWR coverage, §4 checksums).
- `harness.py find-harness <repo>` prints the harness file of a repo. Builders run `harness.py check`; you never build."""


def seed_trs(r, p):
    """TRS skeleton: control table, classification and the §4 SYS copies (with checksums) are generated;
    the TRS writer fills only §1, §5–§9 and §11."""
    f = r.ws / p["trs"]
    if f.exists():
        return
    uc = uc_tools.parse(r.uc_file)
    ver, ucid = uc["control"].get("Version", "1.0"), uc["control"].get("UC ID", r.uc_file.stem[:6])
    blocks = [b for b in uc["blocks"] if b["id"] in p["sys"]]
    a = blocks[0]["attrs"] if blocks else {}
    copies = []
    for b in blocks:
        body = b["raw"].strip().split("\n", 1)[1] if "\n" in b["raw"].strip() else ""
        copies.append(f"#### {b['id']} — {b['title']}  ·  copy of {ucid} v{ver} §{b['subsection'] or b['section']}  ·  "
                      f"sha256:{block_sha(b)}\n{body}")
    name = Path(p["trs"]).stem
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"""# {name} — {r.feature} on `{p['ecu']}`, team {p['team']}

| Document control | |
|---|---|
| TRS ID | {name} |
| Version | 0.1 |
| Status | draft |
| Responsible team | {p['team']} |
| ECU | `{p['ecu']}` |
| Parent UC | {ucid} v{ver} |
| Work-package key | `{p['key']}` |
| Branch | `nivi/{r.feature}--{p['ecu']}--{p['team']}` |

---

## 1. Scope
<!-- TRS writer: 2–4 lines. -->

---

## 2. Revision notes

| Version | Date | Author | Change summary | Trigger (UC CR / derivation change) | Affected requirements |
|---|---|---|---|---|---|
| 0.1 | {dt.date.today()} | SW architect | Initial derivation | {ucid} v{ver} | — |

---

## 3. Classification summary

| Attribute | Value |
|---|---|
| ECU | `{p['ecu']}` |
| Layer (from the team) | {p.get('layer') or uc_tools.layer_of(p['team'])} |
| Responsible team | {p['team']} |

---

## 4. Allocated system requirements (read-only)
<!-- GENERATED by phaseb.py from {ucid} v{ver}. Do not edit: the auditor compares the checksum with the UC. -->

""" + "\n\n".join(copies) + """

---

## 5. Derived software requirements
<!-- NIVI:SWR-PENDING (the TRS writer replaces this line with the SWR blocks) -->

---

## 6. Interfaces

---

## 7. Non-functional slice

---

## 8. Diagnostics slice

---

## 9. Verification

| Requirement | Test ID | Level | Type | Location |
|---|---|---|---|---|

---

## 10. Traceability
<!-- GENERATED by the ASPICE auditor; do not edit. -->

---

## 11. Open points

| ID | Item | Owner | Status |
|---|---|---|---|
""")


def next_swr(r):
    n = 0
    for t in (r.ws / "10-teams").rglob("TRS-*.md"):
        n = max([n] + [int(x) for x in re.findall(r"^#### SWR-(\d+)", t.read_text(), re.M)])
    return n + 1


def snapshot_teams(r, n):
    """Copy of 10-teams before round n, so the round-n review sees only the delta."""
    d = r.dir / "arch-snap" / f"r{n}"
    if not d.exists():
        shutil.copytree(r.ws / "10-teams", d, ignore=shutil.ignore_patterns("reviews"))
    return d


def teams_delta(r, n):
    a = r.dir / "arch-snap" / f"r{n}"
    if not a.exists():
        return ""
    p = sh(["diff", "-ru", "-x", "reviews", "-x", "handoff.md", str(a), str(r.ws / "10-teams")])
    return p.stdout


ARCH_TOOLS = [f"Bash({SCRIPTS / 'uc_tools.py'}:*)", f"Bash(python3 {SCRIPTS / 'uc_tools.py'}:*)",
              "Bash(~/xverse-factory/scripts/uc_tools.py:*)", f"Bash({SCRIPTS / 'phaseb.py'} check-arch:*)",
              "Bash(~/xverse-factory/scripts/phaseb.py check-arch:*)", f"Bash({SCRIPTS / 'harness.py'} find-harness:*)"]


def step_architecture(r):
    a = r.st["loops"].setdefault("arch", {"round": 0, "feedback": None})
    a.setdefault("phase", "arch")
    a.setdefault("trs_done", [])
    rounds = LIM.get("review_rounds", 3)
    d = r.decision("B3-escalation")
    if d and d.startswith("Accept"):
        return DONE
    if d and d.startswith("Stop"):
        raise Human("stopped", "Stopped by the PO at B3.", ["Resume with one more round"])
    if d:
        a["round"], a["phase"] = rounds - 1, "arch"
    r.decision("B3-review-error")       # v0.27.1 (audit #22): Retry = the review runs again (phase stays "review")
    seed_packages(r)
    hf = r.ws / "10-teams" / "handoff.md"
    ref_ecus = [e for e, v in ((CFG.get("liverun") or {}).get("ecu_runtime") or {}).items() if (v or {}).get("references")]
    dirs = [r.root, nivi_paths.XVERSE_KB, nivi_paths.SCORE_KB, HOME, *reference_dirs(ref_ecus),
            *map(Path, settings_of(r.req)["references"])]
    uc = r.uc_file
    while True:
        if a["phase"] == "arch":
            if a["round"] >= rounds:
                raise Human("B3-escalation", f"B3 SW-architecture review: no GO after {a['round']} rounds "
                            f"(last: {a['feedback']}).", ["One more round", "Accept as is (I take ownership)", "Stop here"])
            a["round"] += 1
            n = a["round"]
            snapshot_teams(r, n)
            r.save()
            if a["feedback"]:
                # rework: fix the findings in place, nothing else
                bf = write_brief(r, "sw-architect-rework", [
                    ("Findings to fix", Path(a["feedback"]).read_text()[:12000]),
                    ("Files", "\n".join(f"- {x.relative_to(r.ws)}" for x in sorted((r.ws / "10-teams").rglob("*"))
                                        if x.is_file() and "reviews" not in x.parts)),
                    (f"Previous handoff ({hf})", handoff_of(r)[1]), *ecu_verification_rule(),
                    *reference_section(ref_ecus, "sw-architect"), *po_reference_section(r, "sw-architect")])
                with refund_on_limit(r, lambda: a.update(round=a["round"] - 1)):
                    res = r.llm_c("sw-architect", "opus" if n >= rounds else "sonnet", "sw-architecture",   # v0.10
                                f"REWORK round {n} of the SWE.1/SWE.2 work products of `{r.feature}` ({r.ws / '10-teams'}). "
                                f"Brief: {bf}. Fix exactly the findings, with Edit on the affected blocks only; do not rewrite "
                                f"or re-read files you do not change; UC blocks: `uc_tools.py blocks {uc} <ID>`. Run "
                                f"`{SCRIPTS / 'phaseb.py'} check-arch {r.req}` before finishing." + HANDOFF_RULE.format(f=hf),
                                cwd=r.ws, writes=[r.ws / "10-teams"], add_dirs=dirs, attempt=n, bash=ARCH_TOOLS)
                nxt = "check"
            else:
                bf = write_brief(r, "sw-architect", [
                    ("Inputs", f"- UC (H1-approved, {uc.stat().st_size // 1024} KB, never read it whole): `{uc}`; "
                               f"print blocks with `{SCRIPTS / 'uc_tools.py'} blocks {uc} SYS-01 SIG-02 …`\n"
                               f"- plan `{r.ws / '04-readiness/plan.md'}` · clones under `{r.root}` · flow {flow_of(r)} · stage "
                               f"{(packages(r) or {}).get('stage')}"
                               + (" (company: every package is in stage and built in parallel against the contract; set "
                                  "in_stage: false only for a package the PO deferred, with `deferred: <reason>`)"
                                  if flow_of(r) == "company" else " (increments: S0 app -> S1 ECU -> S2 all)") + "\n"
                               f"- factory harnesses: {', '.join(x.name for x in (HOME / 'harness').glob('*.yaml'))}\n"
                               f"- ECU inventory (PO, interview round 1): {ecu_inventory(r)}"),
                    ("Seeded packages.yaml (allocate every SYS under `unallocated` to the package(s) of the team(s) that implement it; "
                     "several teams = the SYS in each package and one SWR each; delete packages without SYS and the "
                     "`unallocated` key)",
                     f"```yaml\n{(r.ws / '10-teams/packages.yaml').read_text()[:9000]}\n```"),
                    ("Plan", (r.ws / "04-readiness/plan.md").read_text()[:8000] if (r.ws / "04-readiness/plan.md").exists() else ""),
                    ("Factory facts (v0.10)", FACTORY_FACTS),
                    ("Expert skills of the repos (v0.12)", "\n".join(
                        f"- `{x['repo']}`: " + ", ".join(f"`{SKILLS}/{k}/`" for k in skills_of(r.root / x['repo'])) +
                        " (SKILL.md = rules the teams get; references/ = harness recipe, test levels, pitfalls)"
                        for x in {p['repo']: p for p in packages(r)['packages']
                                  if p.get('repo') not in (None, 'TODO') and skills_of(r.root / p['repo'])}.values())
                     or "none"),
                    ("Repo cards (read one only for the repo whose owned paths you set)",
                     "\n".join(f"- `{x['repo']}`: `{nivi_paths.XVERSE_KB}/kb/OKF-autoverse-repo--{'root' if x['repo'] == 'autoverse-root' else x['repo'].replace('/', '__')}.md`"
                               for x in {p['repo']: p for p in packages(r)['packages'] if p.get('repo') not in (None, 'TODO')}.values())),
                    ("UC signals", uc_tools.index(uc_tools.parse(uc), "SIG")),
                    ("X-Verse signal catalog (existing signals, used / free IDs; do not search the KB for these)", catalog_md()),
                    ("UC requirements", uc_tools.index(uc_tools.parse(uc), "SYS").split("\n\n", 1)[-1]),
                    (f"Previous handoff ({hf})", handoff_of(r)[1]), *ecu_verification_rule(),
                    *reference_section(ref_ecus, "sw-architect"), *po_reference_section(r, "sw-architect")])
                with refund_on_limit(r, lambda: a.update(round=a["round"] - 1)):
                    res = r.llm_c("sw-architect", "opus", "sw-architecture",
                                f"Feature `{r.feature}`, request {r.req}. Start with your brief: {bf}. Spec folder: {r.ws}. "
                                f"Write packages.yaml, interface-contract.yaml, swe2-architecture.md (and a harness.yaml only "
                                f"for an in-stage repo without one) into {r.ws / '10-teams'}. Do NOT write TRS files: the "
                                f"orchestrator generates their skeletons and a TRS writer fills them. Run "
                                f"`{SCRIPTS / 'phaseb.py'} check-arch {r.req}` (allocation errors must be 0; TRS errors are "
                                "expected at this point)." + HANDOFF_RULE.format(f=hf),
                                cwd=r.ws, writes=[r.ws / "10-teams"], add_dirs=dirs, attempt=n, bash=ARCH_TOOLS)
                nxt = "trs"
            if res["status"] == "blocked":
                raise Human("B2-blocked", f"SW architect blocked: {res.get('summary')}",
                            ["Retry after I fixed it", "Stop here"], res.get("text", "")[-1500:])
            errs = check_packages(r)
            if errs:
                f = r.ws / "10-teams" / "reviews" / f"arch-check-r{n}.md"
                f.write_text("# Scripted allocation check: FAIL\n\n" + "\n".join(f"- {e}" for e in errs) + "\n")
                a["feedback"] = str(f)
                r.log(f"B2 allocation check: {len(errs)} errors")
                r.save()
                continue
            a["phase"] = nxt
            r.save()
        if a["phase"] == "trs":
            for p in in_stage(r):
                if p["key"] in a["trs_done"]:
                    continue
                seed_trs(r, p)
                ids, contract = contract_ids(r, p)
                c = clone_of(r, p)
                bf = write_brief(r, f"trs-writer-{tag_of(p)}", [
                    ("Package", f"- key `{p['key']}` · team {p['team']} · clone `{c}` · owned paths {p['owned_paths']}\n"
                                f"- TRS skeleton (yours to fill): `{r.ws / p['trs']}` — §4 holds the {len(p['sys'])} allocated "
                                f"SYS copies already; do not edit §4\n- number SWRs from SWR-{next_swr(r):02d}; tests "
                                f"UT-nn / ITC-nn from 01"),
                    ("Contract entries of this package", f"```yaml\n{contract}\n```"),
                    ("Architecture of this ECU", sh(["grep", "-n", "-i", "-A", "40", p["ecu"],
                                                     str(r.ws / "10-teams/swe2-architecture.md")]).stdout[:6000]),
                    ("Where the contract IDs already appear in the owned code", code_excerpts(c, ids, p["owned_paths"])),
                    ("Files in the owned paths", owned_files(c, p["owned_paths"])),
                    *skill_section(c, "trs-writer"),
                    ("Architect handoff", handoff_of(r)[1])])
                res = r.llm_c("trs-writer", "opus", "sw-architecture",
                            f"Write the SWRs of package `{p['key']}` into {r.ws / p['trs']}. Brief: {bf}. Then lint "
                            f"(`{SCRIPTS / 'uc_tools.py'} lint {r.ws / p['trs']}`) and run "
                            f"`{SCRIPTS / 'phaseb.py'} check-arch {r.req}` until both are clean.",
                            cwd=r.ws, writes=[team_dir(r, p)], add_dirs=dirs, attempt=a["round"], bash=ARCH_TOOLS,
                            package=p["key"])
                if res["status"] == "blocked":
                    raise Human("B2-blocked", f"TRS writer blocked on {p['key']}: {res.get('summary')}",
                                ["Retry after I fixed it", "Stop here"], res.get("text", "")[-1500:])
                a["trs_done"].append(p["key"])
                r.save()
            a["phase"] = "check"
        if a["phase"] == "check":
            for p in in_stage(r):
                seed_trs(r, p)          # a package moved into the stage during rework
            fill_copy_checksums(r)
            errs = check_architecture(r)
            if errs:
                f = r.ws / "10-teams" / "reviews" / f"arch-check-r{a['round']}.md"
                f.write_text("# Scripted architecture check: FAIL\n\n" + "\n".join(f"- {e}" for e in errs) + "\n")
                a["feedback"], a["phase"] = str(f), "arch"
                r.log(f"B2 scripted check: {len(errs)} errors")
                r.save()
                continue
            a["phase"] = "review"
            r.save()
        if a["phase"] == "review":
            n = a["round"]
            rev = r.ws / "10-teams" / "reviews" / f"review-B3-r{n}.md"
            prev = a.get("last_review")
            if prev and n > 1:
                delta = teams_delta(r, n)
                df = r.dir / "briefs" / f"arch-delta-r{n}.diff"
                df.parent.mkdir(exist_ok=True)
                df.write_text(delta)
                bf = write_brief(r, "sw-reviewer-delta", [
                    ("Your previous review", Path(prev).read_text()[:10000]),
                    ("What changed since then", f"`{df}` ({len(delta.splitlines())} diff lines)"),
                    ("Scripted check", "PASS (allocation, IDs, lint, SWR coverage, checksums)"), *ecu_verification_rule()])
                q = (f"DELTA review round {n} of the `{r.feature}` architecture. Brief: {bf}. Check only that each "
                     "previous finding is closed and that the changed lines introduce no new contradiction. Do not "
                     "re-review unchanged content. Return the full review as your answer.")
            else:
                bf = write_brief(r, "sw-reviewer", [
                    ("UC index", uc_index(r)), ("Architect handoff", handoff_of(r)[1]),
                    ("packages.yaml", (r.ws / "10-teams/packages.yaml").read_text()[:8000]),
                    ("X-Verse signal catalog (ID collisions: use this, not KB searches)", catalog_md()),
                    ("Scripted check", "PASS (allocation, IDs, lint, SWR coverage, checksums): do not re-verify those"), *ecu_verification_rule()])
                q = (f"Review the SWE.1/SWE.2 architecture of `{r.feature}`. Brief: {bf}. Work products: "
                     f"{r.ws / '10-teams'} (swe2-architecture.md, interface-contract.yaml, in-stage TRS files). "
                     f"Clones: {r.root}. UC blocks: `{SCRIPTS / 'uc_tools.py'} blocks {uc} <ID>`. "
                     "Return the full review as your answer.")
            res = r.llm("sw-reviewer", "opus", "sw-architecture", q, cwd=r.ws, add_dirs=[r.root, nivi_paths.XVERSE_KB, HOME],
                        attempt=n, read_only=True, bash=ARCH_TOOLS[:3])
            if str(res.get("status")) in ("error", "blocked", "continue"):
                # v0.27.1 (audit #22): a reviewer session that crashed, was blocked or gave no verdict is not a review:
                # never architect rework (it reworked against an error text), never a consumed round; review again
                a["review_errors"] = a.get("review_errors", 0) + 1
                (r.ws / "10-teams" / "reviews" / f"review-B3-r{n}-session-error-{a['review_errors']}.md").write_text(
                    f"status {res.get('status')}: {res.get('summary')}\n\n{res.get('text', '')[-3000:]}\n")
                r.log(f"B3 review round {n}: reviewer session {res.get('status')} ({str(res.get('summary'))[:160]}): "
                      f"no verdict, the review runs again (round not consumed)")
                r.save()
                if a["review_errors"] >= 2:
                    a["review_errors"] = 0
                    r.save()
                    raise Human("B3-review-error", f"The B3 reviewer session ended twice without a verdict (last: "
                                f"{res.get('status')}: {str(res.get('summary'))[:300]}). Nothing was reworked.",
                                ["Retry", "Stop here"], res.get("text", "")[-1500:])
                continue
            a["review_errors"] = 0
            rev.write_text(res.get("text", "") + f"\n\nVERDICT: {res['status']}\n")
            if res["status"] == "GO":
                r.save()
                return DONE
            a["feedback"] = a["last_review"] = str(rev)
            a["phase"] = "arch"
            r.save()


def baseline_red_file(r, repo):
    return r.ws / "10-teams" / f"baseline-red-{repo.replace('/', '-')}.md"


def write_baseline_red(r, repo, sha, red, flaky, per_run):
    f = baseline_red_file(r, repo)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(f"# Red at the untouched baseline: {repo} @ {sha[:10]}\n\n{len(per_run)} runs of the unchanged repo "
                 f"({', '.join(str(len(x)) for x in per_run)} failures). These tests MAY fail in every later check; every "
                 f"other test must pass, and every new test too (v0.24). Reported to the repo owner at delivery.\n\n"
                 + "\n".join(f"- `{x}`{' (flaky: failed in some runs only)' if x in flaky else ''}" for x in red) + "\n")


def baseline_red(r, p):
    return set((r.st.get("runs", {}).get("baseline", {}).get(p.get("repo")) or {}).get("red_ids") or [])


def delta_rc(r, p, hy, out, rc):
    """v0.24 verdict = delta to the baseline: red only if a test fails that did not fail at the baseline (or is not an
    accepted known red). Returns (rc, failures left) — failures None when no junit was written (a build failure)."""
    if not rc:
        return 0, set()
    f = junit_fails(out)
    if f is None:
        return rc, None
    left = f - baseline_red(r, p) - set(hy.get("known_red") or [])
    return (1 if left else 0), left


def baseline_note(r, p):
    f = baseline_red_file(r, p["repo"])
    return (f" Tests red at the untouched baseline (they may fail; never chase them, never change them): {f}."
            if f.exists() else "")


def baseline_kept(r, repo, c):
    """v0.27.1 (audit #B1, #5): the baseline record of a repo is kept when it exists and is green (with its baseline
    red): a Retry, a restart or a widen never rebuilds it. A widen must never baseline nivi/<feature> HEAD once a
    record exists: by then HEAD holds the feature's own commits, and a stage-1 breakage would be excused as baseline
    red. Returns the kept record or None (no record, or a red one: the PO's Retry re-runs it)."""
    rec = (r.st.get("runs", {}).get("baseline") or {}).get(repo)
    if not rec or not rec.get("pass"):
        return None
    head = git(c, "rev-parse", f"nivi/{r.feature}", check=False)
    same = bool(head) and head == rec.get("sha")
    r.log(f"B1 baseline {repo}: kept the record @ {str(rec.get('sha'))[:8]} "
          + ("(same commit)" if same else f"(nivi/{r.feature} is at {head[:8]} now: the feature's own code is never "
                                          "the baseline)"))
    return rec


def step_baseline(r):
    for repo in sorted({p["repo"] for p in in_stage(r)}):
        p = next(x for x in in_stage(r) if x["repo"] == repo)
        c, h = clone_of(r, p), harness_of(r, p)
        if baseline_kept(r, repo, c):
            continue
        if git(c, "status", "--porcelain"):
            raise RuntimeError(f"{c} has uncommitted changes before the baseline build")
        if git(c, "rev-parse", "--abbrev-ref", "HEAD") != f"nivi/{r.feature}":
            git(c, "checkout", f"nivi/{r.feature}")
        base = git(c, "rev-parse", "HEAD")
        out = r.dir / "baseline" / repo.replace("/", "-")
        b = sh([str(SCRIPTS / "harness.py"), "build", "--feature", r.feature, "--clone", str(c), "--harness",
                str(h), "--tag", "baseline", "--log", str(out / "build.log")])
        t = sh([str(SCRIPTS / "harness.py"), "test", "--feature", r.feature, "--harness", str(h), "--tag",
                "baseline", "--out", str(out)]) if b.returncode == 0 else b
        known = (r.st.get("known_red") or {}).get(repo) or {}
        if t.returncode and b.returncode == 0 and known.get("tests"):
            # v0.12: a red baseline is accepted only when exactly the tests a CR tracks fail (and nothing else)
            try:
                summ = json.loads((out / "summary.json").read_text())
                tl = (out / "test.log").read_text(errors="replace")
            except (OSError, json.JSONDecodeError):
                summ, tl = {}, ""
            failed = set(re.findall(r"\[  FAILED  \] (\w+\.\w+) \(", tl))
            if failed and failed == set(known["tests"]) and summ.get("failures") == len(failed):
                r.st["runs"].setdefault("baseline", {})[repo] = {"sha": base, "pass": True, "known_red": sorted(failed),
                                                                "cr": known.get("cr"),
                                                                # commits after review_base were never code-reviewed: diff from there
                                                                "review_base": known.get("review_base")}
                r.log(f"B1 baseline {repo} @ {base[:8]}: green with known red {sorted(failed)} ({known.get('cr')})")
                r.save()            # v0.27.1 (audit #B1): a restart keeps the repos already baselined
                continue
        if b.returncode == 0:
            # v0.24 (PO 2026-11-12): the untouched baseline runs `baseline_runs` times; every test that fails in ANY run is
            # baseline red (it may fail later), every other test must pass in every later check, new tests too.
            # One run was not enough: test_platform_owner passed in some baseline runs and failed in others.
            red, per_run = set(), []
            for n_ in range(1, int(LIM.get("baseline_runs", 3)) + 1):
                o_ = out if n_ == 1 else out / f"run-{n_}"
                t_ = t if n_ == 1 else sh([str(SCRIPTS / "harness.py"), "test", "--feature", r.feature, "--harness",
                                           str(h), "--tag", "baseline", "--out", str(o_)])
                f_ = junit_fails(o_) if t_.returncode else set()
                if f_ is None:
                    red = None
                    break
                per_run.append(sorted(f_))
                red |= f_
            if red is not None:
                flaky = sorted(red - set.intersection(*[set(x) for x in per_run])) if per_run else []
                r.st["runs"].setdefault("baseline", {})[repo] = {"sha": base, "pass": True, "red_ids": sorted(red),
                                                                "flaky": flaky, "runs": len(per_run)}
                write_baseline_red(r, repo, base, sorted(red), flaky, per_run)
                r.log(f"B1 baseline {repo} @ {base[:8]}: {len(per_run)} untouched runs, {len(red)} test(s) red at the "
                      f"baseline ({len(flaky)} of them flaky): they may fail later; every other test must pass")
                r.save()            # v0.27.1 (audit #B1)
                continue
        r.st["runs"].setdefault("baseline", {})[repo] = {"sha": base, "pass": t.returncode == 0}
        r.log(f"B1 baseline {repo} @ {base[:8]}: {'green' if t.returncode == 0 else 'RED'}")
        r.save()                    # v0.27.1 (audit #B1)
        if t.returncode:
            raise Human("B1-baseline-red", f"The baseline of {repo} is red before any change (environment, "
                        f"not the feature). Logs: {out}", ["Retry", "Stop here"], (b.stdout + t.stdout)[-1500:])
    r.save()
    return DONE


# ── team crew (C1..C7): one per in-stage package, at most limits.parallel_crews at once

REPO_LOCKS = {}


CONFIG_EXT = (".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".xml", ".sh", ".env", ".properties")
CONFIG_NAMES = ("BUILD", "BUILD.bazel", "CMakeLists.txt", "Makefile", "Dockerfile", ".bazelrc")


def is_config_package(c, p):
    """v0.7.1 (§21.7): a package whose owned files are all configuration (JSON/YAML manifests, build files, shell
    entry points). TDD's "tests must fail first" loop buys little there and cost AEB S1 six test-writer sessions."""
    files = git(c, "ls-files", "--", *p["owned_paths"], check=False).splitlines()
    files += [o for o in p["owned_paths"] if not o.endswith("/") and o not in files]
    return bool(files) and all(f.endswith(CONFIG_EXT) or Path(f).name in CONFIG_NAMES for f in files)


def config_crew(r, p, ps, c, hy, tdir, branch, node):
    """One session (v0.10: Haiku, then Sonnet on round 2) writes the config change and its tests together, runs the harness to green; then the
    normal code review (which also checks that every SWR has a test). On failure: the normal TDD crew."""
    k = p["key"]
    ps["config_rounds"] = ps.get("config_rounds", 0) + 1
    with refund_on_limit(r, lambda: ps.update(config_rounds=ps["config_rounds"] - 1)):
        res = r.llm_c("config-crew", "haiku" if ps["config_rounds"] == 1 else "sonnet", "implementation",   # v0.10
                      f"Package `{k}` (configuration only). Start with your brief: {package_brief(r, p, 'config-crew')}. "
                      f"Clone (cwd): {c}, branch {branch}. HARNESS = `{harness_cmd(r, p, quick=True)}`.{QUICK_NOTE if has_quick(r, p) else ''}{qnx_note(r, p)} Write tests.yaml to {tdir}. "
                      f"Owned paths {p['owned_paths']}, test paths {hy.get('test_paths', [])}."
                      + (f"\nRework: {ps['feedback']}" if ps.get("feedback") else "")
                      + HANDOFF_RULE.format(f=tdir / 'handoff.md'), cwd=c, writes=[c, tdir],
                      add_dirs=[r.ws, nivi_paths.XVERSE_KB, *module_dirs(r, p), *reference_dirs([p.get("ecu", "")]), *map(Path, settings_of(r.req)["references"])], bash=[f"Bash({SCRIPTS / 'harness.py'} check:*)", *qnx_bash(r, p), *XVBENCH_BASH],
                      attempt=ps["config_rounds"], package=k,
                      resume_hint=lambda: f"Uncommitted files of the earlier session: {changed_files(c, 'HEAD')[:30]}")
    changed = changed_files(c, "HEAD")
    okp = p["owned_paths"] + hy.get("test_paths", [])
    outside = [f for f in changed if not any(f.startswith(o) for o in okp)]
    fail = (f"status {res['status']}: {res.get('summary')}" if res["status"] != "done" else
            "nothing changed" if not changed else f"files outside the owned and test paths: {outside}" if outside else
            "tests.yaml missing" if not (tdir / "tests.yaml").exists() else None)
    if not fail:
        out = r.dir / "crews" / tag_of(p) / f"config-{ps['config_rounds']}"
        t = sh(harness_cmd(r, p, out))
        if t.returncode:
            fail = "harness check failed:\n" + t.stdout[-3000:]
    if fail:
        ps["feedback"] = f"config crew: {fail}"
        if ps["config_rounds"] >= 2:
            wip_save(c, f"config-crew {k}")     # parked, not stashed (v0.19)
            r.log(f"C2c {k}: config crew failed twice -> normal TDD crew")
            ps["phase"], ps["config_rounds"] = "tests", 99
        r.save()
        return
    git(c, "add", "-A")
    git(c, "commit", "-m", f"feat({p['team']}): config + tests for {k} (config crew) [NIVI {r.req}]")
    ps["tests_commit"] = git(c, "rev-parse", "HEAD")
    r.log(f"C2c {k}: config crew green -> code review")
    ps["phase"], ps["feedback"], ps["tests_fails"] = "review", None, 0
    r.save()


def sync_branch(r, c, k, branch):
    """v0.19.11 (REQ-001 PR-004): a reopened package works on the current integration, not on the code of its first
    build: nivi/<feature> is merged into the package branch when the branch does not contain it yet. Without this the
    builder tests stale code and the review diff shows the other teams' integrated work as reverted."""
    feat = f"nivi/{r.feature}"
    if sh(["git", "-C", str(c), "merge-base", "--is-ancestor", feat, branch]).returncode == 0:
        return
    m = sh(["git", "-C", str(c), "-c", "user.name=NIVI Factory", "-c", "user.email=nivi-factory@localhost",
            "merge", "--no-ff", "-m", f"sync {feat} into {k} (reopened package) [NIVI {r.req}]", feat])
    if m.returncode:
        git(c, "merge", "--abort", check=False)
        raise Human(f"crew:{k}", f"{k}: merging {feat} into the reopened package branch conflicts.",
                    ["Retry", "Stop here"], m.stdout[-1500:])
    r.log(f"C0 {k}: reopened package synced with {feat} (merge, no rebase)")


def scope_base(c, tests_commit, feat):
    """Where the builder's own changes start: the frozen-tests commit, or, for a branch synced with nivi/<feature>
    after its tests were committed, the sync point (files the merge brought in are other teams' work, not the
    builder's). v0.19.11, REQ-001 PR-004."""
    mb = sh(["git", "-C", str(c), "merge-base", feat, "HEAD"]).stdout.strip()
    if mb and tests_commit and sh(["git", "-C", str(c), "merge-base", "--is-ancestor", tests_commit, mb]).returncode == 0:
        return mb
    return tests_commit


def team_commits(c, base, team, kinds=("feat",)):
    """Audit review #1: this team's own commits since the REPO baseline (subject `feat(<team>)`, and `test(<team>)`
    with kinds), oldest first. Not bounded by review_base: after sync_branch merged nivi/<feature> into the package
    branch, the merge base with nivi/<feature> is the nivi tip, so the package's earlier own commits fell outside."""
    if not base or not team:
        return []
    pre = tuple(f"{x}({team})" for x in kinds)
    out = []
    for ln in git(c, "log", "--reverse", "--no-merges", "--format=%H%x09%s", f"{base}..HEAD", check=False).splitlines():
        sha, _, subj = ln.partition("\t")
        if subj.startswith(pre):
            out.append(sha)
    return out


def team_files(c, base, team, kinds=("feat", "test")):
    """Files changed by this team's own commits since the repo baseline (audit review #1)."""
    files = set()
    for sha in team_commits(c, base, team, kinds):
        files |= set(git(c, "diff-tree", "--no-commit-id", "--name-only", "-r", sha, check=False).splitlines())
    return files


def review_base(c, base, feat=None):
    """The review diff starts where the package branch meets nivi/<feature> (its fork point, or the integration a
    reopened branch was synced to), so it holds only this package's changes, never other teams' work."""
    mb = sh(["git", "-C", str(c), "merge-base", feat, "HEAD"]).stdout.strip() if feat else ""
    return mb or sh(["git", "-C", str(c), "merge-base", base, "HEAD"]).stdout.strip() or base


def crew(r, p):
    act("waiting for its repo (another team of the same repo is working)", pkg=p["key"])
    with LOCK:
        lk = REPO_LOCKS.setdefault(p["repo"], threading.Lock())
    try:
        with lk:
            act("Phase B scripted work (git, checks, hand-over)")
            try:
                return _crew(r, p)
            finally:
                park_wip(r, p)     # v0.27.1 (audit #11): still under the repo lock
    finally:
        ACT.pop(threading.get_ident(), None)


def park_wip(r, p):
    """v0.27.1 (audit #11): the clone is shared by every team of the repo. A crew that leaves `_crew` (human node,
    error, return) with uncommitted work parks it under its own ref (refs/nivi-wip/park-<package>-<time>); the next
    `_crew` of the same package restores it, another team starts on a clean tree."""
    k = p["key"]
    try:
        c = clone_of(r, p)
        if not changed_files(c, "HEAD"):
            return None
        ref = wip_save(c, f"park {k} {dt.datetime.now().strftime('%Y%m%d%H%M%S')}")
    except Exception as e:           # never mask the crew's own outcome
        r.log(f"C0 {k}: could not park the uncommitted work ({e}); it stays in the worktree")
        return None
    if ref:
        ps = r.st.setdefault("packages", {}).setdefault(k, {})
        if ps.get("parked_wip"):      # an earlier park that was never restored: keep it findable
            ps.setdefault("parked_wip_failed", []).append(ps["parked_wip"])
        ps["parked_wip"] = ref
        r.log(f"C0 {k}: uncommitted work parked ({ref}); restored at this package's next crew turn")
        r.save()
    return ref


def _crew(r, p):
    k = p["key"]
    ps = r.st["packages"].setdefault(k, {"phase": "branch", "tests_round": 0, "review_round": 0, "attempt": 0,
                                         "tier": None, "feedback": None})
    c, h = clone_of(r, p), harness_of(r, p)
    hy = yaml.safe_load(h.read_text())
    tdir = team_dir(r, p)
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "reviews").mkdir(exist_ok=True)
    branch = f"nivi/{r.feature}--{p['ecu']}--{p['team']}".lower()
    test_paths = [c / t for t in hy.get("test_paths", [])]
    bl = r.st["runs"]["baseline"][p["repo"]]
    base = bl.get("review_base") or bl["sha"]
    node = f"crew:{k}"
    d = r.decision(node)
    # audit 2026-11-14 (guard "progress fingerprint"): one Tracker per package (loops "tests", "builder", "review");
    # a PO decision for this package is new input: every loop starts fresh
    trk = progress.Tracker(ps.setdefault("progress", {}), pkg=k)
    if d:
        trk.reset()

    if ps["phase"] == "branch":
        if branch in git(c, "branch", "--list", branch):
            git(c, "checkout", branch)
        else:
            git(c, "checkout", "-b", branch, f"nivi/{r.feature}")
        git(c, "config", f"branch.{branch}.pushRemote", NO_PUSH)   # v1.3: a nivi/* branch can never be pushed
        ps["branch"] = branch
        knowledge_pack(r, p, c, hy, tdir)
        ps["phase"] = "tests"
        r.save()
    else:
        git(c, "checkout", branch)
        sync_branch(r, c, k, branch)
    if (pref := ps.get("parked_wip")):
        # v0.27.1 (audit #11): this package's uncommitted work, parked when its crew last stopped, comes back here
        # (and only here: another team of the same repo starts on a clean tree)
        out_ = wip_restore(c, pref)
        if out_.startswith("FAILED"):
            r.log(f"C0 {k}: parked work could not be restored ({out_[:200]}); the ref stays for a manual merge")
            ps.setdefault("parked_wip_failed", []).append(pref)
        else:
            r.log(f"C0 {k}: parked uncommitted work restored ({pref})")
        ps.pop("parked_wip", None)
        r.save()

    if d == BACK_TO_TESTS:      # v0.23.19: the PO sends the package back to the test writer from any team question
        ps["test_returns"] = 1
        return_to_tests(r, p, c, tdir, ps, "the PO sent the work back to the test writer from a team question.")
        ps["tests_round"] = 0
        more_reviews(ps)
        r.save()
        d = None

    while ps["phase"] == "tests" and ps.get("config_rounds", 0) < 2 and not ps.get("cr_reopen") \
            and not ps.get("builder_wip") and ps.get("tests_round", 0) == 0 and is_config_package(c, p):
        config_crew(r, p, ps, c, hy, tdir, branch, node)

    while ps["phase"] in ("tests", "red"):
        if ps["phase"] == "tests":
            # audit 2026-11-14 (wiring): answers of the blocked-test-writer nodes (requirement gap, paths, environment)
            if d and ps.get("req_gap"):
                gap = ps["req_gap"]
                if d.startswith("Fast lane"):
                    had_wip = ps.get("builder_wip")
                    try:
                        trs_fastlane(r, p, c, tdir, ps, gap, node, decision=d)
                    except Human as e:
                        if e.node in PAUSES:
                            r.st.setdefault("decisions", {})[node] = d
                            r.save()
                        raise
                    if not had_wip and ps.get("builder_wip"):
                        take_builder_wip(r, c, ps, k)   # parked by return_to_tests: the test writer's own partial work
                    ps.pop("tw_blocked", None)
                    return crew_again(r, p)
                ps.pop("req_gap", None)
                ps.pop("tw_blocked", None)
                if d.startswith("Builder fixes"):     # offered by a failed fast lane: no new SWR, the tests go on
                    waive = "the PO decided: no new SWR for this change; write the tests for the existing SWRs only"
                    ps["po_note"] = f"{ps['po_note']}; {waive}" if ps.get("po_note") and waive not in ps["po_note"] else waive
                    ps["req_gap_waived"], ps["tests_round"], d = True, 0, None
            if d and d.startswith("Add these paths") and ps.get("needs_paths"):
                add_owned_paths(r, p, ps.pop("needs_paths"))
                ps.pop("tw_blocked", None)
                ps["tests_round"] = 0
                r.save()
                return crew_again(r, p)        # the harness source paths changed: reload them
            if d and d.startswith(TW_RETRY):
                ps.pop("tw_blocked", None)
                d = None
            if d and d.startswith("Give the test writer"):
                ps["tests_round"], d = 0, None
            ps["tests_round"] += 1
            if ps["tests_round"] > LIM.get("attempts_per_tier", 3):
                if d and d.startswith("Accept"):
                    # freeze what the test writer left (a rejected round keeps its work uncommitted) and start the
                    # builder like the normal red -> build path (tier, attempt, feedback)
                    if changed_files(c, "HEAD"):
                        git(c, "add", "-A")
                        git(c, "commit", "-m", f"test({p['team']}): tests accepted by decision for {k} [NIVI {r.req}]")
                    ps["tests_commit"] = git(c, "rev-parse", "HEAD")
                    ps["phase"], ps["tier"], ps["attempt"] = "build", r.start_tier("implementation"), 0
                    ps["feedback"], ps["tests_accepted"] = None, ps["tests_commit"]
                    ps.pop("cr_reopen", None)         # v0.27.1 (audit extras): no red/CR check follows this path
                    got = take_builder_wip(r, c, ps, k)   # v0.27.1 (audit extras) / audit review #9
                    if got:
                        ps["feedback"] = (f"The tests were accepted by the PO (commit {ps['tests_commit'][:10]}); your "
                                          f"earlier uncommitted work was restored: continue from it. Your earlier "
                                          f"handoff: {ps.get('builder_handoff')}.")
                    elif got is False:
                        ps["feedback"] = (f"The tests were accepted by the PO (commit {ps['tests_commit'][:10]})."
                                          + wip_lost_note(ps))
                    r.log(f"C2 {k}: tests accepted by decision ({d}) -> builder, tier {ps['tier']}")
                    r.save()
                    break
                raise Human(node, f"{k}: the test writer did not produce valid red tests in "
                            f"{ps['tests_round'] - 1} rounds. Last problem: {ps['feedback']}",
                            ["Accept the tests as they are", "Give the test writer 3 more rounds", "Stop here"])
            # audit 2026-11-14 (guard "progress fingerprint"): the same tests tree, feedback, verdict, TRS and model as
            # an earlier round = the same answer again (e.g. a blocked test writer retried with the same feedback)
            tw_model = "opus" if ps.get("tests_fails", 0) >= 2 else "sonnet"
            fp_t = progress_fp(r, p, c, hy, ps, tw_model)
            if trk.count("tests", fp_t):
                ps["tests_round"] -= 1          # nothing ran: not a round
                r.save()
                raise Human(node, f"{k}: no progress in the test-writer loop: the test files, the feedback "
                            f"({str(ps.get('feedback'))[:300]}), the TRS and the model are unchanged since an earlier "
                            f"round, so another round would get the same input. Give the test writer 3 more rounds "
                            f"(best with your own instruction on the board), or stop this team?",
                            ["Give the test writer 3 more rounds", "Stop here"])
            fb = f"\nRework: {ps['feedback']}" if ps["feedback"] else ""
            partial = changed_files(c, "HEAD")
            if partial:
                fb += ("\nAn earlier session was interrupted; these files are its uncommitted partial work. Continue "
                       f"from them (read them first, do not start over): {partial[:30]}")
            with refund_on_limit(r, lambda: ps.update(tests_round=ps["tests_round"] - 1)):
                res = r.llm_c("test-writer", "opus" if ps.get("tests_fails", 0) >= 2 else "sonnet", "test-writing",
                            f"Package `{k}`. Start with your brief: {package_brief(r, p, 'test-writer')}. Clone (cwd): {c}, "
                            f"branch {branch}. HARNESS = `{harness_cmd(r, p, quick=True)}`.{QUICK_NOTE if has_quick(r, p) else ''}{qnx_note(r, p)} Write tests.yaml to {tdir}. "
                            f"API skeleton: {'not allowed (the builder code is restored after this round)' if ps.get('builder_wip') else 'not allowed (CR re-entry: the implementation is committed; change only the tests)' if ps.get('cr_reopen') else 'allowed'}, "
                            f"in {hy.get('source_paths', [])}.{baseline_note(r, p)}{fb}{po_note(ps)}"
                            + HANDOFF_RULE.format(f=tdir / 'handoff.md'), cwd=c, writes=[c, tdir], add_dirs=[r.ws, nivi_paths.XVERSE_KB, *module_dirs(r, p), *reference_dirs([p.get("ecu", "")]), *map(Path, settings_of(r.req)["references"])],
                            bash=[f"Bash({SCRIPTS / 'harness.py'} check:*)", *qnx_bash(r, p), *XVBENCH_BASH], attempt=ps["tests_round"], package=k,
                            resume_hint=lambda: f"Uncommitted files of the earlier session: {changed_files(c, 'HEAD')[:30]}")
            trk.seen("tests", fp_t)             # recorded once the session ran (a pause refunds it unrecorded)
            changed = changed_files(c, "HEAD")
            if res["status"] == "done" and not changed and ps.get("cr_reopen") and ps.get("cr") == "ECU-BENCH":
                # v0.19.17 (REQ-001 17:20, visits 173-175): an ECU-bench test that only fails on the live X-Verse
                # cannot be red in the offline harness. "Right test, wrong behaviour, no test change" is a valid
                # answer of the test writer: hand it to the builder instead of asking the test writer again.
                ps.pop("cr_reopen", None)
                ps["tests_fails"], ps["attempt"], ps["tests_commit"] = 0, 0, git(c, "rev-parse", "HEAD")
                ps["phase"], ps["tier"] = "build", r.start_tier("implementation")
                ps["feedback"] = (f"Right test, wrong behaviour on the live X-Verse (the test writer kept the tests: "
                                  f"{res.get('summary')}). The offline harness cannot show this failure; fix the code "
                                  f"so the live ECU test passes. Evidence: {ps.get('cr_feedback') or ps['feedback']}")
                r.log(f"C2 {k}: ECU-bench failure is real behaviour, tests unchanged -> builder, tier {ps['tier']}")
                r.save()
                break
            allowed = hy.get("test_paths", []) + ([] if ps.get("builder_wip") or ps.get("cr_reopen") else hy.get("source_paths", []))   # API skeleton only
            bad = [f for f in changed if not (any(f.startswith(t) for t in allowed) or f.endswith("CMakeLists.txt"))]
            tw_reason = tw_blocked_reason(res, allowed)
            if tw_reason in ("requirement-gap", "needs-paths", "environment") and not (
                    tw_reason == "requirement-gap" and ps.get("req_gap_waived")):
                # audit 2026-11-14 (wiring, blocked reasons): a blocked test writer that no further round can unblock
                # goes to the role / PO that can (capabilities.who_can_fix); was: retried with the same feedback
                ps["tests_round"] -= 1          # not counted against the test writer
                ps["tw_blocked"] = tw_reason
                ps["feedback"] = f"status blocked ({tw_reason}): {res.get('summary')}"
                summ = str(res.get("summary"))[:400]
                if bad:
                    git(c, "checkout", "--", *[f for f in bad if f in tracked(c)], check=False)
                if tw_reason == "requirement-gap":
                    ps["req_gap"] = {"source": "test writer", "ref": str(tdir / "handoff.md"), "why": summ}
                    r.log(f"C2 {k}: the test writer reports a requirement gap (no SWR) -> PO / fast lane")
                    r.save()
                    raise Human(node, f"{k}: the test writer is blocked on a requirement gap: {summ}. Only the TRS "
                                f"writer ({capabilities.who_can_fix(tw_reason)}) can add the SWR (fast lane), then the "
                                f"test writer writes its tests.", TW_REQ_GAP_OPTS)
                if tw_reason == "needs-paths":
                    need = [x for x in (res.get("needs_paths") or []) if isinstance(x, str)]
                    ps["needs_paths"] = need
                    r.log(f"C2 {k}: the test writer needs paths outside its scope: {need[:10]}")
                    r.save()
                    raise Human(node, f"{k}: the test writer needs files outside the package's test / source paths: "
                                f"{need or '(no path list given; see summary)'}. {summ}",
                                (["Add these paths to the package's owned paths"] if need else [])
                                + ["Give the test writer 3 more rounds", "Stop here"])
                r.log(f"C2 {k}: the test writer is blocked by the environment -> PO (no round counted)")
                r.save()
                raise Human(node, f"{k}: the test writer is blocked by the environment (tool, network, docker, disk), "
                            f"not by the tests: {summ}. Fix it, then retry the round.", [TW_RETRY, "Stop here"])
            if res["status"] != "done" or not changed or bad or not (tdir / "tests.yaml").exists():
                ps["feedback"] = (f"status {res['status']}: {res.get('summary')}" if res["status"] != "done" else
                                  "no test files changed" if not changed else
                                  f"you changed non-test files: {bad}; revert them" if bad else "tests.yaml missing")
                if bad:
                    git(c, "checkout", "--", *[f for f in bad if f in tracked(c)], check=False)
                ps["tests_fails"] = ps.get("tests_fails", 0) + 1
                r.save()
                continue
            tl = testlint_gate(r, p, c, hy, tdir, changed, "review" if ps.get("cr_reopen") else "tests")
            if tl:
                ps["feedback"] = tl
                ps["tests_fails"] = ps.get("tests_fails", 0) + 1
                r.save()
                continue
            ps["skeleton"] = [f for f in changed if any(f.startswith(t) for t in hy.get("source_paths", []))]
            git(c, "add", "-A")
            git(c, "commit", "-m", f"test({p['team']}): tests + API skeleton for {k} [NIVI {r.req}]")
            ps["tests_commit"] = git(c, "rev-parse", "HEAD")
            ps["phase"] = "red"
            r.save()
        if ps["phase"] == "red":
            out = r.dir / "crews" / tag_of(p) / f"red-{ps['tests_round']}"
            t = sh(harness_cmd(r, p, out))
            nobuild = red_without_build(t.stdout, out)
            # v0.27.1 (audit #4): NET_FAIL only on the build / fetch output of a run whose tests never ran (a test
            # named *Timeout* or a "Connection refused" inside a test is a test failure, not the network)
            net = net_failure(t.stdout, out) if t.returncode else ""
            if net:
                r.save()   # environment, not the tests: harness.py already retried
                raise Human(node, f"{k}: the harness could not download its dependencies (network), even after "
                            f"retries:\n{net[-800:]}", ["Retry the red check", "Stop here"])
            rc3, _ = delta_rc(r, p, hy, out, t.returncode)     # v0.24: baseline-red failures do not count
            if ps.pop("cr_reopen", None):
                # CHANGE re-entry: the implementation is already committed, so the changed tests are checked against
                # it. Green -> straight to code review; red -> the builder adapts the code to the changed tests.
                ps["tests_fails"], ps["attempt"] = 0, 0
                got = take_builder_wip(r, c, ps, k) if ps.get("builder_wip") else None   # audit review #9
                if got is False:
                    ps["phase"], ps["tier"] = "build", r.start_tier("implementation")
                    ps["feedback"] = (f"The tests were reworked (commit {ps['tests_commit'][:10]}); make every test "
                                      f"pass." + wip_lost_note(ps) + f" Harness now:\n{t.stdout[-2500:]}")
                    if (mixed := ps.pop("mixed_code", None)):
                        ps["feedback"] += f"\nAlso fix every major CODE finding of the code review {mixed}."
                elif got:
                    # v0.23.21: the builder's parked (uncommitted) work comes back in this path too; it was left
                    # parked for ever and the next test writer was told "the builder code is restored after this round"
                    ps["phase"], ps["tier"] = "build", r.start_tier("implementation")
                    ps["feedback"] = (f"The tests were reworked (commit {ps['tests_commit'][:10]}); your earlier "
                                      f"uncommitted work was restored: continue from it and make every test pass. Your "
                                      f"earlier handoff: {ps.get('builder_handoff')}. Harness now:\n{t.stdout[-2500:]}")
                    if (mixed := ps.pop("mixed_code", None)):     # v0.27.1 (audit #21)
                        ps["feedback"] += f"\nAlso fix every major CODE finding of the code review {mixed}."
                elif (mixed := ps.pop("mixed_code", None)):
                    # v0.27.1 (audit #21): the review had code findings too: the builder fixes them now, against the
                    # reworked tests (a green check would only repeat the same REJECT)
                    r.log(f"C3 CR re-entry {k}: test findings fixed by the test writer -> builder fixes the code findings")
                    ps["phase"], ps["tier"] = "build", ps.get("tier") or r.start_tier("implementation")
                    ps["feedback"] = (f"code review REJECT: fix every major CODE finding of {mixed} (its test findings "
                                      f"were fixed by the test writer, commit {ps['tests_commit'][:10]}; do not change "
                                      f"tests)." + (f" Harness now:\n{t.stdout[-2500:]}" if rc3 else ""))
                elif rc3 == 0:
                    r.log(f"C3 CR re-entry {k}: changed tests green on the current implementation -> code review")
                    ps["phase"], ps["feedback"] = "review", None
                else:
                    r.log(f"C3 CR re-entry {k}: changed tests red on the current implementation -> builder")
                    ps["phase"], ps["tier"] = "build", r.start_tier("implementation")
                    ps["feedback"] = f"the tests changed for {ps.get('cr', 'a CHANGE')}; make them pass:\n{t.stdout[-3000:]}"
                r.save()
                break
            if rc3 == 0:
                ps["feedback"] = ("the new tests PASS without any implementation: they do not test the new "
                                  "behaviour; make them fail until the SWRs are implemented")
                git(c, "reset", "--soft", "HEAD~1")   # v0.27.1 (audit #15): keep the tests for the rework (was --hard)
                ps["phase"] = "tests"
                ps["tests_fails"] = ps.get("tests_fails", 0) + 1
            elif nobuild and not ps.get("builder_wip"):
                # (after a C4b return the builder's code is stashed and restored next, so a compile-red is expected)
                # red must mean "assertions fail", not "does not compile": frozen tests that do not compile cost the
                # builder its most expensive session (AEB 2026-11-02: 79 turns, 8.9 M)
                ps["feedback"] = ("the tests do not compile / load, so they cannot be frozen. Make them build against the "
                                  "API skeleton (declarations and stub bodies returning defaults, in the source paths) "
                                  f"and fail on their assertions. Harness:\n{nobuild}")
                git(c, "reset", "--soft", "HEAD~1")   # keep the work uncommitted for the next round
                ps["phase"] = "tests"
                ps["tests_fails"] = ps.get("tests_fails", 0) + 1
            elif (gate := freeze_gate(r, p, c, hy, ps, out, tdir)):
                ps["feedback"] = "the tests cannot be frozen yet: " + gate
                git(c, "reset", "--soft", "HEAD~1")   # keep the work uncommitted for the next round
                ps["phase"] = "tests"
                ps["tests_fails"] = ps.get("tests_fails", 0) + 1
                r.log(f"C3 freeze gate {k}: {gate[:160]}")
            else:
                ps["tests_fails"] = 0
                r.log(f"C3 red check {k}: red as expected")
                ps["phase"], ps["feedback"] = "build", None
                ps["tier"] = r.start_tier("implementation")
                ps["attempt"] = 0
                got = take_builder_wip(r, c, ps, k)    # audit review #9: a failed apply keeps builder_wip
                if got:
                    ps["feedback"] = (f"The tests were reworked after your earlier attempt (now commit "
                                      f"{ps['tests_commit'][:10]}). Your earlier implementation was restored as "
                                      f"uncommitted work: continue from it, do not start over. Your earlier handoff: "
                                      f"{ps.get('builder_handoff')}.")
                elif got is False:
                    ps["feedback"] = (f"The tests were reworked after your earlier attempt (now commit "
                                      f"{ps['tests_commit'][:10]})." + wip_lost_note(ps))
                if (mixed := ps.pop("mixed_code", None)):     # v0.27.1 (audit #21): the code findings still wait
                    ps["feedback"] = ((ps["feedback"] + "\n") if ps.get("feedback") else "") + \
                        f"Fix every major CODE finding of the code review {mixed} (its test findings are fixed)."
            r.save()

    while ps["phase"] in ("build", "review"):
        if d and ps.get("req_gap"):
            # v0.27 (P-004): answer of the requirement-gap node
            gap = ps["req_gap"]      # v0.27.1 (audit #14): popped only once the answer's step succeeded
            if d.startswith("Fast lane"):
                try:
                    trs_fastlane(r, p, c, tdir, ps, gap, node, decision=d)
                except Human as e:
                    if e.node in PAUSES:      # a usage-limit / budget pause: the PO's answer is still to be done
                        r.st.setdefault("decisions", {})[node] = d
                        r.save()
                    raise
                return crew_again(r, p)
            if d.startswith("Builder fixes"):
                ps.pop("req_gap", None)
                ps["req_gap_waived"] = True
                ps["phase"], ps["attempt"], ps["blocked"] = "build", 0, 0
                ps["tier"] = ps.get("tier") or r.start_tier("implementation")
                waive = ("the PO decided: no new SWR for this change. Fix only the code findings; ignore the "
                         "findings that ask for an SWR")
                # v0.27.1 (audit #14): appended to an earlier PO answer (was overwritten); the fixed code gets reviews
                ps["po_note"] = f"{ps['po_note']}; {waive}" if ps.get("po_note") and waive not in ps["po_note"] else waive
                more_reviews(ps)
                ps["feedback"] = f"fix the code findings of {gap['ref']} (not the requirement ones)"
                r.log(f"C6 {k}: PO decision -> no new SWR, builder fixes the code findings")
                r.save()
                d = None
            elif d and not d.startswith("Fast lane"):
                ps.pop("req_gap", None)      # v0.27.1 (audit #14): any other answer closes the gap question
        if d and ps.get("test_returns", 0) > LIM.get("attempts_per_tier", 3):
            # answer of the "frozen tests defective N times" node (builder or code review), v0.19
            if d.startswith("Give the test writer"):
                ps["test_returns"] = 1
                src = ps.pop("tr_source", "review" if ps["phase"] == "review" else "builder")
                tr_why = ps.pop("tr_why", "")
                # v0.27.1 (audit extras): the builder's own defect summary (stored when routed), not the last feedback
                why = (tr_why if src == "testlint" else
                       f"the code review {ps.get('last_review')} has major findings only on the tests (target: tests)."
                       if src == "review" else f"the builder found them defective: {tr_why or ps.get('feedback')}")
                return_to_tests(r, p, c, tdir, ps, why)
                ps["tests_round"] = 0
                more_reviews(ps)     # v0.23.21: the reworked tests get review rounds too (was: 1 review, then asked again)
                r.log(f"C4b {k}: PO decision -> test writer gets 3 more rounds")
                r.save()
                return crew_again(r, p)
            if d.startswith("Accept"):
                ps["test_returns"] = 0
                ps["tests_accepted"] = ps.get("tests_commit") or True   # v0.23.21: the builder may not send them back
                src = ps.pop("tr_source", None)
                ps.pop("tr_why", None)
                r.log(f"C4b {k}: PO accepted the frozen tests as they are ({d}, {src or 'review'})")
                if src == "testlint":
                    ps["testlint_head"] = tests_key(c, hy)               # lint accepted: on to the code review
                elif ps["phase"] == "review":
                    break                     # the review's findings were on the tests only: package done
                d = None
        if ps["phase"] == "build":
            if d and d.startswith("Give the builder"):
                ps["tier"], ps["attempt"], d = "opus", 0, None
                ps["blocked"] = 0
                for x_ in ("foreign_fails", "fail_sig", "fail_ids", "fail_repeats",   # 3 fresh attempts
                           "nochange", "recheck_only",      # v0.27.1 (audit #2/#20): a real builder session next
                           # audit review #3: the PO's answer is new input (often a harness fix by the conductor): a
                           # no-change "done" after it must reach the check, not re-raise the same node from old prints
                           "checked_fp", "reviewed_fp", "env_sig", "env_repeats"):
                    ps.pop(x_, None)
                ps["foreign_ask_off"] = True      # the PO chose the builder over the foreign-test question
            if d and d.startswith(RECHECK):
                # audit review #3: answer of the no-change node: only the check runs again (e.g. after a harness fix)
                for x_ in ("checked_fp", "reviewed_fp", "nochange"):
                    ps.pop(x_, None)
                ps["recheck_only"], d = True, None
                r.log(f"C4 {k}: PO decision -> the check runs again, no builder session")
            if d and d.startswith(ENV_FIXED):
                # audit review #2: the PO fixed the environment: one more check; the same result again goes straight
                # back to the PO (env_repeats stays at 1, so one identical result reaches the limit)
                ps["env_po_retries"] = ps.get("env_po_retries", 0) + 1
                ps["env_repeats"] = 1 if ps.get("env_sig") else 0
                ps["recheck_only"], d = True, None
                r.log(f"C4 {k}: PO fixed the environment ({ps['env_po_retries']}x) -> the check runs again")
            if d == FOREIGN_KR and ps.get("foreign_fails"):
                # v0.23.24: the PO accepts them as known red: into the package harness, then only the check runs again
                hy["known_red"] = sorted(set(hy.get("known_red") or []) | set(ps.pop("foreign_fails")))
                h.write_text(h.read_text().rstrip("\n") + "\n# v0.23.24 PO decision " + now() + ": known red (not this team's tests)\n"
                             + yaml.safe_dump({"known_red": hy["known_red"]}, sort_keys=False)
                             if "known_red:" not in h.read_text() else _replace_known_red(h.read_text(), hy["known_red"]))
                (tdir / "known-red.md").write_text("# Known red (PO decision, not this team's tests; report to the repo owner)\n\n"
                                                   + "\n".join(f"- `{x}`" for x in hy["known_red"]) + "\n")
                ps["recheck_only"], d = True, None
                r.log(f"C4 {k}: PO accepted {len(hy['known_red'])} foreign test(s) as known red -> check again, no builder session")
            if d and d.startswith("Add these paths") and ps.get("needs_paths"):
                add_owned_paths(r, p, ps.pop("needs_paths"))     # v0.27.1 (audit extras): popped after the grant
                ps["attempt"], d = 0, None
                ps["review_bonus"] = ps.get("review_bonus", 0) + 1   # v0.19.1: the code after a grant gets a review
            ps["attempt"] += 1
            if ps["tier"] == "human":
                raise Human(node, f"{k}: the builder failed 3 times on Sonnet and 3 times on Opus. "
                            f"Last failure: {str(ps['feedback'])[:600]}",
                            ["Give the builder 3 more Opus attempts", "Stop here"])
            fb = f"\nPrevious attempt failed:\n{ps['feedback']}" if ps["feedback"] else ""
            recheck = ps.pop("recheck_only", False)
            # v0.13: the test diff (up to 12k chars, re-read every turn) is a file now; the brief names the new tests
            tdiff = git(c, "show", "--format=", ps["tests_commit"], check=False)
            tdf = r.dir / "crews" / tag_of(p) / f"tests-{ps['tests_commit'][:10]}.diff"
            tdf.parent.mkdir(parents=True, exist_ok=True)
            tdf.write_text(tdiff)
            tnames = list(dict.fromkeys(re.sub(r"\s+", " ", m) for ln in tdiff.splitlines() if ln.startswith("+")
                                        for m in re.findall(TESTS_RE, ln)))
            bb = package_brief(r, p, "builder", [
                (f"Frozen tests (commit {ps['tests_commit'][:10]})", git(c, "show", "--stat", "--format=", ps["tests_commit"], check=False)),
                ("New tests", (", ".join(tnames)[:2500] or "(see the diff)") + f"\n\nFull test diff ({tdiff.count(chr(10))} lines): "
                 f"`{tdf}`; Read only the part of the test you are making pass (offset/limit, or Grep -n the test name)."),
                ("API skeleton by the test writer (fill the bodies; keep the signatures the tests use)",
                 "\n".join(f"- `{x}`" for x in ps.get("skeleton", [])))])
            pre_fp = tree_fp(c)      # v0.27.1 (audit extras): content hash of HEAD + diff + untracked (was: names)
            spec_changed = []
            if recheck:          # v0.23.24: the code did not change; only the check runs again
                res = {"status": "done", "summary": "check again after a PO decision (no builder session)"}
            else:
              guard = snap_files(guarded_spec_files(r, p, h, tdir))    # v0.27.1 (audit #9)
              try:
               with refund_on_limit(r, lambda: ps.update(attempt=ps["attempt"] - 1)):
                 res = r.llm_c("builder", ps["tier"], "implementation",
                             f"Package `{k}`. Start with your brief: {bb}. "
                             f"Clone (cwd): {c}, branch {branch}. HARNESS = `{harness_cmd(r, p, quick=True)}`.{QUICK_NOTE if has_quick(r, p) else ''}{qnx_note(r, p)} Design note: {tdir / 'design.md'}.{baseline_note(r, p)}{fb}{po_note(ps)}"
                             + HANDOFF_RULE.format(f=tdir / 'handoff.md'),
                             cwd=c, writes=[c, tdir], deny=test_paths, add_dirs=[r.ws, nivi_paths.XVERSE_KB, *module_dirs(r, p), *reference_dirs([p.get("ecu", "")]), *map(Path, settings_of(r.req)["references"])],
                             bash=[f"Bash({SCRIPTS / 'harness.py'} check:*)", *qnx_bash(r, p), *XVBENCH_BASH], attempt=ps["attempt"], package=k,
                             resume_hint=lambda: f"Uncommitted files of the earlier session: {changed_files(c, 'HEAD')[:30]}")
              finally:
                spec_changed = restore_files(guard)    # the builder may change no harness / TRS / tests.yaml
            fail = None
            if spec_changed:
                r.log(f"C4 {k}: the builder changed {spec_changed} (spec / harness files it may not write): restored")
            tp = hy.get("test_paths", [])
            need_t = [x for x in (res.get("needs_paths") or []) if isinstance(x, str)]
            # audit 2026-11-14 (wiring, blocked reasons): the builder's own `reason` enum routes first, through the
            # capability matrix (frozen-tests -> test writer, requirement-gap -> TRS writer, needs-paths /
            # environment -> PO); the old summary heuristics only when it gave none
            reason = blocked_reason(res) if res.get("status") == "blocked" and not recheck else None
            fixer = capabilities.who_can_fix(reason) if reason else None
            on_tests = res["status"] == "blocked" and (fixer == "test-writer" if reason else (
                (need_t and all(any(t in x for t in tp) for x in need_t))
                or re.search(r"frozen tests?|test code", str(res.get("summary")), re.I)))
            # v0.27.1 (audit #3): a report about the frozen tests is no requirement gap, and the PO's waiver holds
            if (res.get("status") == "blocked" and not recheck and not on_tests and not ps.get("req_gap_waived")
                    and (fixer == "trs-writer" if reason else
                         REQ_GAP_RE.search(f"{res.get('summary', '')} {str(res.get('text', ''))[-3000:]}"))):
                # v0.27 (P-004): the builder says the change has no SWR: a requirement gap, straight to the PO
                ps["req_gap"] = {"source": "builder", "ref": str(tdir / "handoff.md"),
                                 "why": str(res.get("summary"))[:500]}
                r.log(f"C4 {k}: the builder reports a requirement gap (no SWR) -> PO / fast lane, no harness run")
                r.save()
                raise Human(node, f"{k}: the builder is blocked on a requirement gap: {str(res.get('summary'))[:400]}. "
                            f"Fast lane: the TRS writer adds the SWR, then the test writer writes its tests.",
                            REQ_GAP_OPTS)
            post_fp = tree_fp(c)
            # (a builder blocked by the environment goes to the environment node, also with no change)
            idle = res.get("status") == "blocked" and not recheck and post_fp == pre_fp and reason != "environment"
            # v0.27.1 (audit #2): "done" with the very tree that was already reviewed (REJECT) or checked (red): the
            # verdict stands; no harness, no review, the attempt counts (was: attempt reset -> builder + harness forever)
            stale = None
            if not recheck and res.get("status") in ("done", "ok"):     # audit review #7: not on error sessions
                if post_fp == ps.get("reviewed_fp") and ps.get("last_verdict") in ("REJECT", "RETURN"):
                    stale = f"the code review {ps.get('last_review')} ({ps['last_verdict']})"
                elif post_fp == ps.get("checked_fp"):
                    stale = "the last failed check"
            sbase = scope_base(c, ps["tests_commit"], f"nivi/{r.feature}")
            touched = changed_files(c, sbase)
            frozen = [f for f in touched if any(f.startswith(t) for t in hy.get("test_paths", []))]
            outside = [f for f in touched if not any(f.startswith(o) for o in p["owned_paths"]) and f not in frozen]
            ran_check = False
            if frozen:
                fail = f"you changed frozen tests {frozen}; they were reverted"
                revert_paths(c, ps["tests_commit"], frozen)
                if outside:      # v0.27.1 (audit extras): out-of-scope files are reverted too
                    revert_paths(c, sbase, outside)
                    fail += f"; files outside the owned paths were reverted too: {outside}"
            elif outside:
                fail = f"you changed files outside the owned paths: {outside}; they were reverted"
                revert_paths(c, sbase, outside)      # v0.27.1 (audit extras): reverted like frozen tests, reported
                r.log(f"C4 {k}: files outside the owned paths reverted: {outside[:10]}")
            elif reason == "needs-paths" or (on_tests and not ps.get("tests_accepted")):
                # audit 2026-11-14 (wiring, #21): routed below (owned-paths node / C4b test writer); a full check of
                # code the builder itself reports as blocked decides nothing
                fail = f"builder reported blocked ({reason or 'frozen tests'}): {res.get('summary')}"
                r.log(f"C4 {k}: builder blocked ({reason or 'frozen tests'}) -> routed without a harness run")
            elif idle:
                # v0.27 (P-004): blocked and nothing changed: the code is the one already checked, no harness run
                fail = f"builder reported blocked without changing anything: {res.get('summary')}"
                r.log(f"C4 {k}: builder blocked with no change -> no harness run")
            elif stale:
                ps["nochange"] = ps.get("nochange", 0) + 1
                fail = (f"you reported done, but nothing changed since {stale}: its verdict stands (no check, no review "
                        f"ran). Make the changes it asks for: {ps.get('feedback')}")
                r.log(f"C4 {k}: builder done with no change since {stale} ({ps['nochange']}x) -> no harness run")
                if ps["nochange"] >= 2:
                    ps["feedback"] = fail
                    r.save()
                    raise Human(node, f"{k}: the builder reported 'done' {ps['nochange']} times without changing anything "
                                f"since {stale}; that verdict stands. Give the builder 3 more Opus attempts (best with "
                                f"your own instruction on what to change), run the check again with no builder session "
                                f"(e.g. after you fixed the harness), or stop this team?",
                                ["Give the builder 3 more Opus attempts", RECHECK, "Stop here"])
            else:
                ps.pop("nochange", None)
                out = r.dir / "crews" / tag_of(p) / f"build-{ps['attempt']}"
                # audit 2026-11-14 (guard "progress fingerprint"): the same code, tests, TRS, feedback and verdict as
                # an earlier checked attempt (a cycle A's checked_fp / reviewed_fp guard above does not see)
                fp_b = None if recheck or reason == "environment" else progress_fp(r, p, c, hy, ps)
                if fp_b and trk.count("builder", fp_b):
                    ps["feedback"] = (f"no progress: your code is the same as at an earlier attempt that was already "
                                      f"checked with this feedback: {str(ps.get('feedback'))[:1500]}")
                    r.log(f"C4 {k}: builder loop repeated an earlier input (code, tests, TRS, feedback) -> PO, no harness run")
                    r.save()
                    raise Human(node, f"{k}: no progress in the builder loop: the code in the owned paths, the frozen "
                                f"tests, the TRS, the feedback and the last verdict ({ps.get('last_verdict')}) are the same "
                                f"as at an earlier checked attempt; the check would repeat its verdict. Give the builder "
                                f"3 more Opus attempts (best with your own instruction on what to change), or stop "
                                f"this team?", ["Give the builder 3 more Opus attempts", "Stop here"])
                if reason == "environment":
                    # audit 2026-11-14 (wiring): the builder itself reports an environment problem: A's environment
                    # node below (no attempt counted, Retry runs the check only), no harness run first
                    env = f"the builder reports: {str(res.get('summary'))[:900]}"
                else:
                    t = sh(harness_cmd(r, p, out))
                    env = env_failure(t.stdout, out) if t.returncode else ""
                if env:
                    # v0.27.1 (audit #20): network / fetch failure or no test result at all: the environment, not the
                    # code; no builder attempt is counted and Retry runs only the check again
                    ps["attempt"] -= 1
                    ps["recheck_only"] = True
                    # audit review #2: the same environment result twice with nothing changed: a retry cannot help;
                    # only the PO (fix the environment, give the builder, stop) moves on
                    sig = env_sig(env)
                    ps["env_repeats"] = ps.get("env_repeats", 0) + 1 if sig == ps.get("env_sig") else 1
                    ps["env_sig"] = sig
                    if ps["env_repeats"] >= 2:
                        r.log(f"C4 {k}: the same environment result {ps['env_repeats']}x -> PO only")
                        r.save()
                        raise Human(node, f"{k}: the check failed {ps['env_repeats']} times with the same environment "
                                    f"result and nothing changed; another retry would repeat it. Fix the environment "
                                    f"and tell me, give the builder 3 more Opus attempts, or stop this team: "
                                    f"{env[-900:]}\nLog: {out}", [ENV_FIXED, "Give the builder 3 more Opus attempts",
                                                                 "Stop here"])
                    r.save()
                    raise Human(node, f"{k}: {'the builder is blocked' if reason == 'environment' else 'the check failed'} "
                                f"for an environment reason, not the builder's code (no attempt counted): "
                                f"{env[-900:]}\nLog: {out}",
                                ["Retry the check (no builder session)", "Give the builder 3 more Opus attempts",
                                 "Stop here"])
                ps.pop("env_sig", None)          # audit review #2: a check that ran ends an environment streak
                ps.pop("env_repeats", None)
                ran_check = True
                if fp_b:
                    trk.seen("builder", fp_b)
                rc_, note_ = foreign_triage(r, p, c, hy, h, ps, out, t.returncode, node,
                                            ask=not ps.get("foreign_ask_off"))   # v0.23.24
                if rc_ and not recheck:
                    circle_check(r, p, c, hy, ps, out, rc_, node)    # v0.23.24: same failures twice -> evidence + PO
                if rc_:
                    fail = "harness check failed:\n" + t.stdout[-3500:] + note_
                else:
                    git(c, "add", "-A")
                    git(c, "commit", "-m", f"feat({p['team']}): {k} review round {ps['review_round'] + 1} attempt {ps['attempt']} ({ps['tier']}) [NIVI {r.req}]", check=False)
                    # v0.27.1 (audit #25): the package's own base (its fork from nivi/<feature>), not the repo baseline
                    pbase = review_base(c, base, f"nivi/{r.feature}")
                    sa_out = tdir / "evidence" / "static-analysis" / str(ps["attempt"])
                    s = sh([str(SCRIPTS / "harness.py"), "sa", "--feature", r.feature, "--clone", str(c),
                            "--harness", str(h), "--base", pbase, "--out", str(sa_out)])
                    if s.returncode == 1:
                        fail = "static analysis found blocking errors:\n" + (sa_out / "static-analysis.md").read_text()[-3000:]
                    elif s.returncode:
                        r.log(f"static analysis unavailable: {s.stderr[-300:]}")
                    ps["sa_report"] = str(sa_out / "static-analysis.md")
                    if not fail:     # v0.20.6: SWE.4 evidence (coverage, mutation, MISRA C++:2023), no LLM
                        q_out = tdir / "evidence" / "quality" / str(ps["attempt"])
                        qr = sh([str(SCRIPTS / "harness.py"), "quality", "--feature", r.feature, "--clone", str(c),
                                 "--harness", str(h), "--base", pbase, "--out", str(q_out)])
                        if (q_out / "quality.md").exists():
                            ps["quality_report"] = str(q_out / "quality.md")
                        if qr.returncode == 1:
                            fail = ("quality gates failed (config.yaml quality):\n"
                                    + (q_out / "quality.md").read_text()[-3000:])
                        elif qr.returncode:
                            r.log(f"quality evidence incomplete: {(qr.stdout + qr.stderr)[-300:]}")
            if spec_changed and fail:     # restored before the check ran: a green check stands, only reported
                fail += f"\nYou changed {spec_changed} (harness / TRS / tests.yaml are not yours to write); restored."
            if on_tests and ps.get("tests_accepted"):
                # v0.23.21: the PO accepted these tests (took ownership): the builder implements against them
                on_tests = False
                fail = (f"the PO accepted the frozen tests as they are; implement against them (do not ask for test "
                        f"changes). Your report: {res.get('summary')}")
            if on_tests:
                # C4b: the frozen tests themselves are defective -> back to the test writer (one round), with the
                # builder's findings; the builder's work is stashed and restored after the next red check
                ps["test_returns"] = ps.get("test_returns", 0) + 1
                if ps["test_returns"] > LIM.get("attempts_per_tier", 3):
                    # v0.27.1 (audit extras): the builder's defect summary is what the test writer gets on "Give ..."
                    ps["tr_source"], ps["tr_why"] = "builder", str(res.get("summary"))[:1500]
                    r.save()
                    raise Human(node, f"{k}: the builder found the frozen tests defective {ps['test_returns'] - 1} "
                                f"times. Last: {str(res.get('summary'))[:400]}", ["Give the test writer 3 more rounds", "Accept the tests as they are (I take ownership)", "Stop here"])
                return_to_tests(r, p, c, tdir, ps, res.get("summary"))
                ps["tests_round"] = 0         # v0.27.1 (audit extras): a fresh test-writer round count, like every C4b
                return crew_again(r, p)
            if res["status"] == "blocked" and not str(fail or "").startswith("you changed files outside"):
                # v0.24.2 (REQ-002 XV-STUDIO 089/090): asked for paths even when the check is red too (the red check
                # is the consequence); was skipped, so the circle detector asked about builder attempts instead
                need = [x for x in (res.get("needs_paths") or []) if isinstance(x, str)]
                if reason == "needs-paths" or (reason is None and (need or re.search(
                        r"owned path|outside (the|its|my) (owned|scope)", str(res.get("summary")), re.I))):
                    ps["needs_paths"] = need
                    r.save()
                    # v0.27.1 (audit extras): "Add these paths" only with a path list (with none it did nothing)
                    raise Human(node, f"{k}: the builder needs files outside the package's owned paths: "
                                f"{need or '(no path list given; see summary)'}. {res.get('summary', '')[:300]}",
                                (["Add these paths to the package's owned paths"] if need else
                                 ["Give the builder 3 more Opus attempts"]) + ["Stop here"])
                fail = fail or f"builder reported blocked: {res.get('summary')}"
            if res["status"] == "blocked":
                # v0.23.21 (REQ-002 XV-STUDIO): a builder that is blocked for a reason no script can fix (no paths, no
                # test defect) was counted as a failed attempt over and over; the second block in a row asks the PO
                ps["blocked"] = ps.get("blocked", 0) + 1
                ps["last_blocked"] = str(res.get("summary"))[:500]
                if ps["blocked"] >= 2:
                    ps["feedback"] = fail
                    r.save()
                    raise Human(node, f"{k}: the builder reported 'blocked' {ps['blocked']} times in a row. Last: "
                                f"{str(res.get('summary'))[:500]}",
                                ["Give the builder 3 more Opus attempts", "Stop here"])
            else:
                ps["blocked"] = 0
                ps.pop("last_blocked", None)
            if fail:
                ps["feedback"] = fail
                if ran_check:      # v0.27.1 (audit #2): the tree this verdict is about; "done" on it again = no change
                    ps["checked_fp"] = tree_fp(c)
                nxt = r.ladder("implementation", MODELS.get(ps["tier"], ps["tier"]), ps["attempt"])
                if nxt != ps["tier"]:
                    ps["tier"], ps["attempt"] = nxt, 0
                r.log(f"C4 {k}: attempt failed -> next tier {ps['tier']}: " + re.sub(r"\s+", " ", str(fail))[:300])
                r.save()
                continue
            ps["phase"], ps["feedback"] = "review", None
            r.save()
        if ps["phase"] == "review":
            if d and ps.get("no_progress") == "review":
                # audit 2026-11-14 (wiring): answer of the "no progress in the review loop" node
                ps.pop("no_progress", None)
                if d.startswith("Accept"):
                    r.log(f"C6 {k}: PO accepted the code as is after a repeated review input ({d})")
                    break
                if d.startswith("Give the builder"):
                    ps.update({"phase": "build", "tier": "opus", "attempt": 0, "blocked": 0,
                               "feedback": f"code review REJECT, fix every major finding: {ps.get('last_review')}"})
                    for x_ in ("nochange", "recheck_only"):
                        ps.pop(x_, None)
                    more_reviews(ps)
                    r.save()
                    d = None
                    continue
            head_ = tests_key(c, hy)       # v0.23.19: the tests' content, not the commit (a freeze commit changes HEAD)
            if ps.get("testlint_head") != head_:
                tl = testlint_gate(r, p, c, hy, tdir, git(c, "diff", "--name-only", f"{review_base(c, base, 'nivi/' + r.feature)}..HEAD").splitlines(), "review")
                if tl:
                    ps["test_returns"] = ps.get("test_returns", 0) + 1
                    if ps["test_returns"] > LIM.get("attempts_per_tier", 3):
                        ps["tr_source"], ps["tr_why"] = "testlint", tl
                        r.save()
                        raise Human(node, f"{k}: the static test lint found defective tests {ps['test_returns'] - 1} "
                                    f"times: {tl[:400]}", ["Give the test writer 3 more rounds",
                                                           "Accept the tests as they are (I take ownership)", "Stop here"])
                    return_to_tests(r, p, c, tdir, ps, tl)
                    ps["tests_round"] = 0
                    r.save()
                    return crew_again(r, p)
                ps["testlint_head"] = head_
            done_reviews = len(list((tdir / "reviews").glob("code-review-*.md")))
            ps["review_round"] = min(ps["review_round"], done_reviews) + 1   # a stop before a review is not a round
            if ps["review_round"] > LIM.get("review_rounds", 3) + ps.get("review_bonus", 0):
                ps["review_round"] -= 1      # re-checked on resume; the decision below decides what happens
                if d and d.startswith("Accept"):
                    break
                if d and d.startswith("Give the builder"):
                    ps.update({"phase": "build", "tier": "opus", "attempt": 0})
                    more_reviews(ps)     # v0.23.21: keeps code-review-N.md numbering (round 0 overwrote review 1)
                    d = None
                    continue
                raise Human(node, f"{k}: code review REJECT after {ps['review_round'] - 1} rounds "
                            f"(last: {ps.get('last_review')}).",
                            ["Accept the code as is (I take ownership)", "Give the builder 3 more Opus attempts", "Stop here"])
            rev = tdir / "reviews" / f"code-review-{ps['review_round']}.md"
            diff = git(c, "diff", f"{review_base(c, base, 'nivi/' + r.feature)}..HEAD")
            dfile = r.dir / "crews" / tag_of(p) / f"review-{ps['review_round']}.diff"
            dfile.parent.mkdir(parents=True, exist_ok=True)
            dfile.write_text(diff)
            if ps.get("reviewed_head") and ps.get("last_review") and ps["review_round"] > 1:
                # delta round: only the fixes since the last review, against its findings
                ddelta = dfile.with_name(f"review-{ps['review_round']}-delta.diff")
                ddelta.write_text(git(c, "diff", f"{ps['reviewed_head']}..HEAD"))
                q = (f"DELTA code review round {ps['review_round']} of package `{k}` (team {p['team']}, language "
                     f"{hy.get('language')}). Your previous review: {ps['last_review']}. Changes since then: {ddelta}. "
                     f"Static analysis: {ps.get('sa_report', 'none')}. Quality evidence (coverage, surviving mutants, MISRA): "
                     f"{ps.get('quality_report', 'none')}. Check that every previous major finding is fixed "
                     f"and the delta adds no new defect; do not re-review unchanged code (full diff, only if needed: "
                     f"{dfile}). Clone (read-only): {c}. Return the full review as your answer.{po_note(ps)}")
            else:
                q = (f"Review package `{k}` (team {p['team']}, language {hy.get('language')}). Start with the brief "
                     f"{package_brief(r, p, 'code-reviewer')} (ignore its handoff's reasoning: judge the diff). Diff vs baseline: "
                     f"{dfile}. Tests: {tdir / 'tests.yaml'}. Static analysis: {ps.get('sa_report', 'none')}. "
                     f"Quality evidence: {ps.get('quality_report', 'none')} (a surviving mutant or an uncovered changed "
                     "line is a test finding, target tests). "
                     f"Clone (read-only): {c}. Return the full review as your answer.{po_note(ps)}")
            head = git(c, "rev-parse", "HEAD")
            # v0.7.1 (§21.7): Opus only where judgement on logic is the product; config diffs, small diffs and delta
            # rounds (are the findings fixed?) go to Sonnet
            nlines = sum(1 for ln in diff.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---")))
            delta = bool(ps.get("reviewed_head") and ps.get("last_review") and ps["review_round"] > 1)
            rtier = "sonnet" if (is_config_package(c, p) or nlines <= LIM.get("small_diff_lines", 200) or delta) else "opus"
            stands = False
            if ps.get("reviewed_head") == head and ps.get("last_verdict") in ("REJECT", "RETURN") \
                    and ps.get("last_review") and Path(ps["last_review"]).exists():
                stands = True
                # v0.23.19: nothing changed since the last review (e.g. after a restart): its verdict stands, no new
                # review session and no new round (REQ-002 SCORE-COM 067/069 re-reviewed an empty delta)
                ps["review_round"] -= 1
                rev = Path(ps["last_review"])
                res = {"status": ps["last_verdict"], "text": rev.read_text()}
                r.log(f"C6 {k}: no change since the last review; its verdict {res['status']} stands (no review session)")
            else:
                # audit 2026-11-14 (guard "progress fingerprint"): the same code, tests, TRS and last verdict as at an
                # earlier review round (a cycle back to reviewed code; A's reviewed_head guard sees only the last one)
                fp_r = progress_fp(r, p, c, hy, ps)
                if trk.count("review", fp_r):
                    ps["review_round"] -= 1        # no review ran: not a round
                    ps["no_progress"] = "review"
                    r.log(f"C6 {k}: review loop repeated an earlier input -> PO, no review session")
                    r.save()
                    raise Human(node, f"{k}: no progress in the code-review loop: the code, the tests, the TRS and the "
                                f"last verdict ({ps.get('last_verdict')}, {ps.get('last_review')}) are the same as at an "
                                f"earlier review round; a new review would repeat it.",
                                ["Accept the code as is (I take ownership)", "Give the builder 3 more Opus attempts",
                                 "Stop here"])
                with refund_on_limit(r, lambda: ps.update(review_round=ps["review_round"] - 1)):
                    res = r.llm("code-reviewer", rtier, "code-review", q,
                                cwd=c, add_dirs=[r.ws, r.dir, *module_dirs(r, p), *reference_dirs([p.get("ecu", "")]), *map(Path, settings_of(r.req)["references"])], attempt=ps["review_round"], package=k, read_only=True)
                res = infer_verdict(res)
                if str(res.get("status", "")).upper() not in ("APPROVE", "REJECT", "RETURN") and ps.get("review_errors", 0) < 2:
                    # v0.23.19: a review session without a verdict is a session failure, not a test defect: run the
                    # review again (not counted as a round); was routed as C4b "frozen tests defective"
                    ps["review_errors"] = ps.get("review_errors", 0) + 1
                    ps["review_round"] -= 1
                    r.log(f"C6 {k}: the review session ended without a verdict ({res.get('status')}); the review runs again")
                    r.save()
                    continue
                ps["review_errors"] = 0
                trk.seen("review", fp_r)          # only a review with a verdict is a turn
                ps["reviewed_head"] = head
                ps["reviewed_fp"] = tree_fp(c)       # v0.27.1 (audit #2)
                if rev.exists():     # v0.23.22: a reopened package starts at round 1 again; keep the earlier review
                    rev.rename(rev.with_name(f"{rev.stem}-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.md"))
                rev.write_text(res.get("text", "") + f"\n\nVERDICT: {res['status']}\n")
                ps["last_review"] = str(rev)
                ps["last_verdict"] = str(res["status"]).upper()
            if res["status"] == "APPROVE":
                break
            tg = major_targets(res.get("text", ""))
            if "requirement" in tg and ps.get("req_gap_waived"):
                tg.discard("requirement")    # the PO decided: no new SWR for this change
                if not tg:
                    r.log(f"C6 {k}: the only major findings ask for an SWR; the PO waived it -> done")
                    break
            # audit 2026-11-14 (wiring): route only to a role whose writes cover the fix (capabilities.fixers, in
            # ROUTE_ORDER): requirement -> TRS writer (req-gap node), tests -> test writer, code -> builder
            roles = capabilities.fixers(tg)
            if "trs-writer" in roles:
                # v0.27 (P-004): no builder session that can only answer "blocked" (REQ-002 PR-007: 2 sessions, 1.5 h)
                ps["req_gap"] = {"source": "code review", "ref": str(rev)}
                r.log(f"C6 {k}: the code review found a requirement gap (no SWR to trace the change to) -> PO / fast lane")
                r.save()
                raise Human(node, f"{k}: the code review {rev} says the change has no SWR to trace to (requirement "
                            f"gap{', plus test findings' if 'tests' in tg else ''}). Neither the builder nor the test "
                            f"writer may fix that. Fast lane: the TRS writer adds the SWR (in review, CR file written), "
                            f"then the test writer writes its tests and the code review runs again.", REQ_GAP_OPTS)
            mixed = roles == ["test-writer", "builder"] and ps.get("test_returns", 0) < LIM.get("attempts_per_tier", 3)
            if mixed:
                # v0.27.1 (audit #21): test AND code findings: the test writer fixes the test findings first (the
                # builder's committed work is kept: CR re-entry), then the builder gets the code findings
                # (mixed_code); was: the builder alone, which may not touch the tests
                ps["test_returns"] = ps.get("test_returns", 0) + 1
                ps["mixed_code"] = str(rev)
                return_to_tests(r, p, c, tdir, ps, f"the code review {rev} has major findings on the tests and on the "
                                                   f"code: fix only the TEST findings (target: tests); the builder "
                                                   f"fixes the code findings after you.")
                ps["tests_round"] = 0
                r.log(f"C6 {k}: review REJECT with test + code findings -> test writer first, then the builder")
                r.save()
                return crew_again(r, p)
            if roles == ["test-writer"]:
                # v0.13: every major finding is on the frozen tests -> straight to the test writer (no builder session
                # that can only answer "blocked"); the committed implementation is kept and re-checked against the
                # fixed tests (was: reset --hard to before the tests, so the builder rebuilt everything)
                ps["test_returns"] = ps.get("test_returns", 0) + 1
                if ps["test_returns"] > LIM.get("attempts_per_tier", 3):
                    ps["tr_source"] = "review"
                    r.save()
                    raise Human(node, f"{k}: code review found defective tests {ps['test_returns'] - 1} times. "
                                f"Last review: {rev}", ["Give the test writer 3 more rounds", "Accept the tests as they are (I take ownership)", "Stop here"])
                return_to_tests(r, p, c, tdir, ps, f"the code review {rev} has major findings only on the tests "
                                                   f"(target: tests).")
                ps["tests_round"] = 0
                r.save()
                return crew_again(r, p)
            ps["phase"], ps["feedback"] = "build", f"code review REJECT, fix every major finding: {rev}"
            if not stands:      # v0.27.1 (audit #2): a verdict that merely stands gives no fresh attempts
                ps["attempt"] = 0
            # v0.23.7 (REQ-002 SCORE-COM, session 026): a config-crew package reaches review without a builder tier;
            # its first builder after a REJECT ran with model None and died silently
            ps["tier"] = ps.get("tier") or r.start_tier("implementation")
            r.save()
    ps["phase"], ps["head"] = "done", git(c, "rev-parse", "HEAD")
    for x_ in ("po_note", "foreign_ask_off", "fail_sig", "fail_ids", "fail_repeats", "no_progress", "tw_blocked"):
        ps.pop(x_, None)
    trk.reset()       # audit 2026-11-14: a done package starts every loop fresh (reopen, failure routing)
    r.log(f"C7 {k}: done @ {ps['head'][:8]}")
    r.save()
    return DONE


def add_owned_paths(r, p, paths):
    """PO-approved scope change of one package: extend owned_paths in packages.yaml and record it."""
    f = r.ws / "10-teams" / "packages.yaml"
    y = yaml.safe_load(f.read_text())
    for q in y["packages"]:
        if q["key"] == p["key"]:
            q["owned_paths"] = sorted(set(q["owned_paths"]) | set(paths))
            p["owned_paths"] = q["owned_paths"]
    f.write_text(yaml.safe_dump(y, sort_keys=False, allow_unicode=True))
    with (r.ws / "10-teams" / "reviews" / "scope-changes.md").open("a") as s:
        s.write(f"- {now()} {p['key']}: owned paths + {paths} (approved by the PO at a human node)\n")
    r.log(f"scope change {p['key']}: + {paths}")
    grant_harness_paths(r, p, paths)


def grant_harness_paths(r, p, paths):
    """v0.19.10: a granted path is also a source path of the package's harness (the builder edits it and its build
    compiles it), so granted code is never first built on the PO's X-Verse (REQ-001 aeb_probe)."""
    hf = r.ws / p["harness"] if p.get("harness") else None
    if not hf or not hf.exists():
        return
    lines = hf.read_text().splitlines()
    if "source_paths:" not in [x.split("#")[0].strip() for x in lines]:
        return
    i = [n for n, x in enumerate(lines) if x.split("#")[0].strip() == "source_paths:"][0]
    have = {x.split("#")[0].strip().lstrip("- ").strip() for x in lines[i + 1:] if x.startswith("  -")}
    j = i + 1
    while j < len(lines) and lines[j].startswith("  -"):
        j += 1
    new = [f"  - {x}   # granted by the PO ({now()[:10]})" for x in paths if x not in have]
    if new:
        hf.write_text("\n".join(lines[:j] + new + lines[j:]) + "\n")
        r.log(f"scope change {p['key']}: harness source paths + {[x for x in paths if x not in have]}")


# v0.27 (P-004, REQ-002 PR-007): a finding or a builder report that says the change has no SWR to trace to is a
# requirement gap: neither the builder nor the test writer can fix it, only the TRS writer (fast lane)
# v0.27.1 (audit #3): "no new SWR needed", "no requirement violation", "no requirement change" are the opposite of a
# gap (negative lookaheads); the real cases ("No SWR in the index covers it", "the TRS has no bridge SWR", "no SWR to
# trace to", "Check 1 (trace to an SWR)") still match
# audit review #6: also "no requirement findings", "No SWR deviations", "no requirements were violated", "no SWRs
# changed"; the trace alternative only in a negative context ("does not trace to an SWR"; "all code traces to an SWR"
# is the opposite of a gap)
_NOT_A_GAP = (r"(?!\s+(?:is\s+|was\s+|are\s+|were\s+|have\s+been\s+|has\s+been\s+)?(?:needed|required|necessary|"
              r"chang\w*|violat\w*|issues?|problems?|concerns?|gaps?|impact\w*|findings?|deviations?|affected)\b)")
REQ_GAP_RE = re.compile(r"\bno (?:(?!needed|required)\w+ ){0,2}SWRs?\b(?!-)" + _NOT_A_GAP
                        + r"|\b(?:not|no|never|cannot|can't|nothing|without|\w+n't)\b[^.|;\n]{0,40}?\btrace(?:s|d)? (?:back )?to an? SWR\b(?!-)" + _NOT_A_GAP
                        + r"|\bnot (?:covered by|in) (?:any|an?) SWR\b(?!-)"
                        r"|\buntraced\b|\bTRS has no\b(?!\s+(?:gap|problem|issue)s?\b)|\bno requirements?\b" + _NOT_A_GAP
                        + r"|\bnothing to trace\b|\bwithout an? SWR\b(?!-)", re.I)
BLOCKED_REASONS = ("requirement-gap", "frozen-tests", "needs-paths", "environment", "boundary", "other")   # P-006: boundary -> SIA desk


def blocked_reason(res):
    """Audit 2026-11-14 (C, guard 5): the `reason` enum a blocked agent puts in its NIVI-RESULT (roles/_common.md);
    from res["reason"], else a `"reason": "x"` / `reason: x` in res["text"]; None when absent or not in the enum.
    Routing on it is wired in crew() (see capabilities.who_can_fix)."""
    if not isinstance(res, dict):
        return None
    v = str(res.get("reason") or "").strip().lower()
    if not v:
        # audit review #5: free text ("Reason: environment variable missing", "for this reason: other teams") is never
        # a routing reason; only the literal JSON field ("reason": "<enum>", quoted key and value) of a result block
        m = re.search(r"""^\s*(?:NIVI-RESULT:?\s*)?\{?[^\n]*?"reason"\s*:\s*"([A-Za-z-]+)"\s*[,}]?\s*$""",
                      str(res.get("text") or ""), re.M)
        v = m.group(1).lower() if m else ""
    return v if v in BLOCKED_REASONS else None


RECHECK = "Run the check again (no builder session)"         # audit review #3
ENV_FIXED = "I fixed the environment, retry the check"        # audit review #2


def env_sig(env):
    """Audit review #2: an environment result without numbers / paths of the run (two identical results = no change)."""
    return hashlib.sha256(re.sub(r"\d+", "N", re.sub(r"\S*/crews/\S*", "", str(env))).encode()).hexdigest()[:16]


REQ_GAP_OPTS = ["Fast lane: the TRS writer adds the SWR, then the test writer (Recommended)",
                "Builder fixes the code findings only (no new SWR)", "Stop here"]
# audit 2026-11-14 (wiring): a blocked TEST WRITER with a requirement gap; "Builder fixes ..." (offered again by a failed
# fast lane) means "no new SWR" in the tests phase too (handled there)
TW_REQ_GAP_OPTS = [REQ_GAP_OPTS[0], "Give the test writer 3 more rounds", "Stop here"]
TW_RETRY = "Retry the test writer round (nothing counted)"


def progress_fp(r, p, c, hy, ps, *extra):
    """Audit 2026-11-14 (guard "progress fingerprint"): the input of one crew loop turn = the package's owned + test
    paths in the clone (HEAD, diff, untracked), the feedback, the last verdict and the TRS bytes."""
    trs = r.ws / p["trs"] if p.get("trs") else None
    th = hashlib.sha256(trs.read_bytes()).hexdigest() if trs and trs.is_file() else ""
    paths = [x for x in [*(p.get("owned_paths") or []), *(hy.get("test_paths") or [])] if x]
    return progress.fingerprint(c, paths, [ps.get("feedback"), ps.get("last_verdict"), th, *extra])


def tw_blocked_reason(res, allowed=()):
    """The reason of a blocked test writer: the enum first (blocked_reason), else the old signals (a requirement-gap
    sentence, a needs_paths list outside what it may write); None = an ordinary failed round (retry)."""
    if res.get("status") != "blocked":
        return None
    rs = blocked_reason(res)
    if rs:
        return rs
    if REQ_GAP_RE.search(f"{res.get('summary', '')} {str(res.get('text', ''))[-3000:]}"):
        return "requirement-gap"
    need = [x for x in (res.get("needs_paths") or []) if isinstance(x, str)]
    if need and any(not any(x.startswith(a) for a in allowed) for x in need):
        return "needs-paths"
    return None


def major_targets(text):
    """Targets (code / tests / requirement) of the MAJOR findings of a code review (findings table rows or `target: x`
    lines). v0.27: a code finding that says the change traces to no SWR is a `requirement` finding."""
    out = set()
    for ln in text.splitlines():
        if re.search(r"\bmajor\b", ln, re.I):
            cells = [x.strip().strip("`*").lower() for x in ln.split("|")]
            m = re.search(r"target[:\s|]*(code|tests|requirements?)", ln, re.I)
            tg = {m.group(1).lower()} if m else {x for x in cells if x in ("code", "tests", "requirement", "requirements")}
            tg = {"requirement" if x.startswith("requirement") else x for x in tg}
            if "code" in tg and REQ_GAP_RE.search(ln):
                tg = (tg - {"code"}) | {"requirement"}
            out |= tg
    return out


def tests_key(c, hy):
    """v0.23.19: fingerprint of the package's committed test files (paths from harness test_paths), so testlint is
    skipped only when the tests themselves did not change."""
    tp = [t for t in (hy.get("test_paths") or []) if t]
    if not tp:
        return git(c, "rev-parse", "HEAD")
    ls = sh(["git", "-C", str(c), "ls-files", "-s", "--", *tp]).stdout
    return "t:" + hashlib.sha1(ls.encode()).hexdigest()


SPEC_STATE_TAG = "[phase-b-state]"


def reopen_phase(text, phase=None):
    """v0.27 (P-004, REQ-002 PR-007): (phase, fast, refusal) of a reopen from its feedback file. A `Lane: fast` CR
    defaults to the tests phase; a PR with `New behaviour: yes` never reopens at build (the builder can only answer
    "blocked": no SWR, frozen tests)."""
    fast = bool(re.search(r"\bLane\W*:\W*fast\b", text, re.I))
    phase = phase or ("tests" if fast else "build")
    if phase == "build" and re.search(r"^\W*New behaviou?r\W*:\W*yes\b", text, re.I | re.M):
        return phase, fast, ("adds new behaviour (New behaviour: yes): take the fast lane: changes/CR-nnn.md "
                             "(Lane: fast) with the new SWR in the team's TRS,")
    return phase, fast, None


def commit_spec_state(r, why):
    """v0.27 (P-004): commit the Phase B spec state (10-teams, changes, problems) in the local specs repo, so the fast
    lane compares a CR with the state just before it (fastlane.py), not with the H1 baseline (REQ-002 CR-002: all of
    Phase B's own SWE.1/SWE.2 output counted as the CR, "5 packages, use the full flow"). Never pushed."""
    top = git(r.ws, "rev-parse", "--show-toplevel", check=False)
    if not top:
        return None
    paths = [str(r.ws / x) for x in ("10-teams", "changes", "problems") if (r.ws / x).exists()]
    if not paths:
        return None
    git(top, "add", "--", *paths, check=False)
    if sh(["git", "-C", top, "diff", "--cached", "--quiet"]).returncode == 0:
        return None
    git(top, "commit", "-q", "-m", f"{r.req} Phase B spec state: {why} {SPEC_STATE_TAG}", check=False)
    return git(top, "rev-parse", "--short", "HEAD", check=False)


def next_cr(ws):
    return 1 + max([0] + [int(m) for f in (ws / "changes").glob("CR-*.md") for m in re.findall(r"^CR-(\d+)", f.name)])


def trs_fastlane(r, p, c, tdir, ps, gap, node, decision=None):
    """v0.27 (P-004, REQ-002 PR-007): requirement gap -> fast lane inside the run. The TRS writer adds the missing SWR(s)
    to this package's TRS only (Status in review, CR file written), scripted guards (no other TRS / UC change, new SWR
    present, lint clean), the spec state is committed, then the test writer writes the tests for the committed code."""
    trs = r.ws / p["trs"]
    keep = {t: t.read_bytes() for t in (r.ws / "10-teams").rglob("TRS-*.md") if t != trs}
    keep.update({u: u.read_bytes() for u in r.ws.glob("UC-*.md")})
    # v0.27.1 (audit #9/#14): the package's own spec files except its TRS (harness, tests.yaml, ...) are not the TRS
    # writer's; its TRS is snapshotted so a failed fast lane leaves no partial SWRs behind
    guard = snap_files(guarded_spec_files(r, p, harness_of(r, p), tdir, allow=[trs], role="trs-writer"))
    trs_before = trs.read_bytes() if trs.exists() else None
    arch_before = set(check_architecture(r))     # v0.27.1 (audit #14): check-arch as a delta (errors it adds)
    first = next_swr(r)
    (r.ws / "changes").mkdir(exist_ok=True)
    cr = r.ws / "changes" / f"CR-{next_cr(r.ws):03d}.md"
    cr.write_text(f"# {cr.stem} — {p['key']}: requirement gap found by the {gap['source']} (fast lane, in the run)\n\n"
                  f"- Lane: fast · Package: {p['key']} · new SWRs from SWR-{first:02d}\n"
                  f"- Found: {now()} in `{gap['ref']}`" + (f" · builder: {gap['why']}" if gap.get("why") else "") + "\n"
                  f"- Decided at node `{node}` ({decision or r.st.get('decisions', {}).get(node, 'PO / policy')})\n\n"
                  f"## New SWRs\n")    # v0.27.1 (audit #14): the decision text itself (it was popped already)

    def undo():
        if trs_before is not None:
            trs.write_bytes(trs_before)
        cr.unlink(missing_ok=True)
        for t, b in keep.items():
            if t.exists() and t.read_bytes() != b:
                t.write_bytes(b)
        restore_files(guard)
    try:
        res = r.llm_c("trs-writer", "opus", "sw-architecture",
                  f"FAST LANE {cr.stem} (requirement gap). Package `{p['key']}`, TRS {trs}. Read the findings in "
                  f"{gap['ref']} that say the change has no SWR to trace to"
                  + (f" (builder report: {gap['why']})" if gap.get("why") else "") +
                  f". The implementation is already committed in {c} (branch nivi/{r.feature}): read it for the exact "
                  f"values. Add the missing SWR block(s) to this TRS only, numbered from SWR-{first:02d}, in the format of "
                  f"the existing SWR blocks: parent = the SYS copied in §4 that the behaviour serves, `Status | in review`, "
                  f"Source names {cr.stem} and the finding IDs; add their §9 verification rows (next free test IDs) and a "
                  f"§2 revision row. One testable requirement per behaviour. Never edit §4, the UC, another TRS or any "
                  f"code. Append to {cr} one line per new SWR: `- SWR-nn: <title> (parent SYS-nn)`. Then run "
                  f"`{SCRIPTS / 'uc_tools.py'} lint {trs}` and `{SCRIPTS / 'phaseb.py'} check-arch {r.req}` until both "
                  f"are clean.",
                  cwd=r.ws, writes=[team_dir(r, p), r.ws / "changes"], add_dirs=[c, r.ws], bash=ARCH_TOOLS,
                  attempt=1, package=p["key"])
    except BaseException:
        undo()          # a pause / crash in the session: nothing half-written stays
        raise
    why = []
    for n_ in restore_files(guard):
        why.append(f"{n_} changed (restored): only {trs.name} and {cr.name} may change")
    if res.get("status") == "blocked":
        why.append(f"the TRS writer is blocked: {str(res.get('summary'))[:300]}")
    for t, b in keep.items():
        if t.exists() and t.read_bytes() != b:
            t.write_bytes(b)
            why.append(f"{t.name} changed (restored): only {trs.name} may change")
    new = sorted({int(x) for x in re.findall(r"^#### SWR-(\d+)", trs.read_text(), re.M) if int(x) >= first})
    if not new:
        why.append(f"no new SWR (from SWR-{first:02d}) in {trs.name}")
    if sh([str(SCRIPTS / "uc_tools.py"), "lint", str(trs)]).returncode:
        why.append(f"{trs.name} does not lint clean")
    errs = [e for e in check_architecture(r) if e not in arch_before]
    if errs:
        why.append(f"check-arch (new errors): {'; '.join(errs[:3])}")
    if why:
        undo()          # v0.27.1 (audit #14): a retry starts from the same TRS (no partial SWRs, no orphan CR file)
        ps["req_gap"] = gap
        r.save()
        raise Human(node, f"{p['key']}: the fast lane {cr.stem} did not finish: {'; '.join(why)}",
                    ["Fast lane again (retry)", "Builder fixes the code findings only (no new SWR)", "Stop here"])
    ids = ", ".join(f"SWR-{n:02d}" for n in new)
    sha = commit_spec_state(r, f"{cr.stem} fast lane {p['key']}: {ids}")
    return_to_tests(r, p, c, tdir, ps, f"{cr.stem}: new {ids}.")
    ps["feedback"] = (f"FAST LANE {cr.stem}: new {ids} in {trs} (Status in review) for code that is already committed. "
                      f"Write the tests for them, mapped in tests.yaml to these SWRs (unit tests with the real values, and "
                      f"a wiring test through the real entry point), and fix the test findings in {gap['ref']}. Keep "
                      f"every existing test ID. Do not touch the implementation.")
    ps["cr"], ps["tests_round"], ps["test_returns"] = cr.stem, 0, 0
    ps.pop("req_gap_waived", None)
    ps.pop("req_gap", None)      # v0.27.1 (audit #14): only after the fast lane succeeded
    more_reviews(ps)
    r.log(f"C6r {p['key']}: requirement gap -> fast lane {cr.stem}: {ids} added (spec state {sha}) -> test writer")
    r.save()


def return_to_tests(r, p, c, tdir, ps, why):
    """C4b: send a package back to the test writer because its frozen tests are defective."""
    n = ps.get("test_returns", 1)
    ho = tdir / f"handoff-builder-{n}.md"
    if (tdir / "handoff.md").exists():
        ho.write_text((tdir / "handoff.md").read_text())
    ref = wip_save(c, f"builder {p['key']} {n}")
    if ref:
        if ps.get("builder_wip") and ps["builder_wip"] != ref:     # audit review #9: a kept, unrestored ref
            ps.setdefault("builder_wip_failed", []).append(ps["builder_wip"])
        ps["builder_wip"] = ref
    ps["builder_handoff"] = str(ho)
    base = r.st.get("runs", {}).get("baseline", {}).get(p["repo"], {}).get("sha")
    # audit review #1: this team's feat commits since the REPO baseline (a review_base range ends at the nivi tip
    # once sync_branch merged it in, which hid the package's own earlier commits), or a package built before (head)
    if ps.get("head") or team_commits(c, base, p.get("team")):
        # the implementation is already committed (e.g. a code review asked for missing tests): the reworked tests
        # are checked against it (green check -> code review), not by a red check that would discard them
        ps["cr_reopen"] = True
    ps["feedback"] = (f"the builder could not use your committed tests (they are frozen for it): {why} "
                      f"Its findings and the exact test fixes are in {ho}. Fix only the defects in the test code; "
                      f"keep every test ID and the behaviour it checks. The implementation is intentionally absent.")
    ps["phase"] = "tests"
    ps.pop("tests_accepted", None)      # new tests: a PO acceptance of the old ones no longer applies
    ps.pop("recheck_only", None)        # v0.27.1 (audit #20): the next builder turn is a real session
    r.log(f"C4b {p['key']}: frozen tests defective -> back to the test writer (return {n})")


def more_reviews(ps):
    """v0.23.21: the PO gave the package more rounds: 3 more code reviews from here, numbered on (code-review-N.md is
    never overwritten; resetting review_round to 0 overwrote review 1 and the old round count asked again at once)."""
    ps["review_bonus"] = max(ps.get("review_bonus", 0), ps.get("review_round", 0))


def infer_verdict(res):
    """v0.24.2: a review session that ends with status 'done' but states its verdict in the summary or as the final
    VERDICT line is that verdict (REQ-002 XV-STUDIO 085-087: 'REJECT: ...' read as no verdict, two extra sessions)."""
    st = str(res.get("status", "")).upper()
    if st in ("APPROVE", "REJECT", "RETURN"):
        return res
    import re as _re
    m = _re.search(r"\bVERDICT\s*[:=]\s*\**\s*(APPROVE|REJECT|RETURN)\b", res.get("text", "") or "", _re.I) \
        or _re.match(r"\W*(APPROVE|REJECT|RETURN)\b", res.get("summary", "") or "", _re.I) \
        or _re.match(r"[^.:]{0,40}:\s*(APPROVE|REJECT|RETURN)\b", res.get("summary", "") or "")
    if m:
        return {**res, "status": m.group(1).upper()}
    return res


def po_note(ps):
    """v0.23.21: the PO's own answer from the board, given to every session of the package until it is done (it was
    put in `feedback`, which the next routing step overwrote: REQ-002 SCORE-COM 074 never saw "test writer fixes R1+R2")."""
    return (f"\n\nPO DECISION (binding, from the board; follow it): {ps['po_note']}" if ps.get("po_note") else "")


PACKAGE_COUNTERS = ("tests_round", "tests_fails", "attempt", "review_round", "test_returns")
PACKAGE_STALE = ("review_bonus", "builder_wip", "needs_paths", "testlint_head", "tr_source", "tr_why", "fail_sig",
                 "fail_ids", "fail_repeats", "foreign_fails", "nochange", "checked_fp", "reviewed_fp", "mixed_code",
                 "recheck_only",     # v0.27.1 (audit extras)
                 "env_sig", "env_repeats", "env_po_retries",     # audit review #2
                 "progress", "no_progress", "tw_blocked")   # audit 2026-11-14 wiring: fresh progress tracker


def reset_package(ps, **updates):
    """v0.19: every path that sends a package back from outside its crew (reopen, failure routing, ECU bench) starts
    all loop counters fresh; a counter left over from an earlier round stopped SCORE-COM after one review
    (REQ-001 2026-11-10: test_returns 3 from 2026-11-03 + 1)."""
    ps.update({c: 0 for c in PACKAGE_COUNTERS})
    for x in ("tests_accepted", "blocked", "po_note", "req_gap", "req_gap_waived",   # v0.23.21: a reopen is new work
              # v0.27.1 (audit extras): no leftover grants, parked builder refs, lint keys or circle evidence either
              *PACKAGE_STALE):
        ps.pop(x, None)
    ps.update(updates)
    return ps


RUN_LOOPS = ("integration", "system", "ecu-bench")


def reset_run_loops(r, system=False):
    """v0.27.1 (audit #17): a reopen or widen is new work: the B11 / B13 / B14 fix-loop counters (and the PO's extra
    loops) start at 0, and the H2 disk release runs again for the new images. A widen also rebuilds the system-test
    bench of the wider stage (system_ready)."""
    for k in RUN_LOOPS:
        r.st["loops"].pop(k, None)
        r.st["loops"].pop(f"{k}-extra", None)
    r.st.pop("disk_released", None)
    if system:
        r.st["system_ready"] = False


WIP_REF = "refs/nivi-wip"     # v0.19: private refs of the factory; never refs/stash (shared with ~/autoverse)


def wip_save(c, label):
    """Park uncommitted work (tracked + untracked, not ignored) as a commit under refs/nivi-wip/... and clean the
    worktree. Replaces `git stash push -u`: worktrees share refs/stash with ~/autoverse (constitution rule 1)."""
    if not changed_files(c, "HEAD"):
        return None
    git(c, "add", "-A")
    sha = git(c, "stash", "create", f"nivi-wip {label}")      # object only: no ref, no reflog entry
    if not sha:
        return None
    ref = f"{WIP_REF}/{re.sub(r'[^A-Za-z0-9._-]+', '-', label).strip('-')}"
    git(c, "update-ref", ref, sha)
    git(c, "restore", "--source=HEAD", "--staged", "--worktree", ":/")
    git(c, "clean", "-fdq")
    return ref


def take_builder_wip(r, c, ps, k):
    """Audit review #9: bring the builder's parked work (ps["builder_wip"]) back. True = restored (ref dropped, key
    popped); False = the apply failed: builder_wip stays (the ref is kept for the next try / a manual merge) and the
    failure is logged; None = nothing parked."""
    wref = ps.get("builder_wip")
    if not wref:
        return None
    out_ = restore_wip(c, wref)
    if str(out_).startswith("FAILED") or (wref is True and re.search(r"CONFLICT|error:", str(out_))):
        r.log(f"C4b {k}: the builder's parked work could not be restored ({str(out_)[:200]}); kept as {wref}")
        return False
    ps.pop("builder_wip", None)
    r.log(f"C4b {k}: builder work restored ({str(out_)[:120]})")
    return True


def wip_lost_note(ps):
    return (f" Your earlier uncommitted work could NOT be restored automatically (it is kept under "
            f"{ps.get('builder_wip')}; `git stash show -p {ps.get('builder_wip')}` shows it): take what still applies "
            f"from it. Your earlier handoff: {ps.get('builder_handoff')}.")


def restore_wip(c, wref):
    """Parked builder work back: True = parked by a factory before v0.19 in refs/stash; a ref name = refs/nivi-wip."""
    return git(c, "stash", "pop", check=False) if wref is True else wip_restore(c, wref)


def wip_restore(c, ref):
    """Bring parked work back as uncommitted changes and drop the private ref. v0.27.1 (audit #15): the ref is
    dropped only when the apply succeeded; a failed apply keeps it (nothing parked is ever lost)."""
    p = sh(["git", "-C", str(c), "-c", "user.name=NIVI Factory", "-c", "user.email=nivi-factory@localhost",
            "stash", "apply", ref])
    if p.returncode:
        return f"FAILED to apply {ref} (ref kept): {(p.stdout + p.stderr).strip()[-400:]}"
    git(c, "update-ref", "-d", ref, check=False)
    return p.stdout.strip()


def tree_fp(c):
    """v0.27.1 (audit #2, crew extras): fingerprint of the worktree = HEAD + `git diff HEAD` + the untracked files'
    names and contents (the file names alone missed a builder that rewrote an already changed file)."""
    hsh = hashlib.sha1(git(c, "rev-parse", "HEAD", check=False).encode())
    hsh.update(sh(["git", "-C", str(c), "diff", "HEAD", "--binary"]).stdout.encode(errors="replace"))
    for f in sorted(x for x in git(c, "ls-files", "--others", "--exclude-standard", check=False).splitlines() if x):
        hsh.update(b"\0" + f.encode())
        try:
            hsh.update(hashlib.sha1((Path(c) / f).read_bytes()).digest())
        except OSError:
            pass
    return hsh.hexdigest()


def snap_files(paths):
    """v0.27.1 (audit #9/#14): bytes of spec files a session must not change (None = absent)."""
    return {Path(x): (Path(x).read_bytes() if Path(x).is_file() else None) for x in paths if x}


def restore_files(snap):
    """Put every snapshotted file back as it was (re-written, re-deleted); returns the names that had changed."""
    changed = []
    for f, b in snap.items():
        cur = f.read_bytes() if f.is_file() else None
        if cur == b:
            continue
        if b is None:
            f.unlink()
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b)
        changed.append(f.name)
    return changed


def guarded_spec_files(r, p, h, tdir, allow=(), role="builder"):
    """v0.27.1 (audit #9): the package's harness, TRS, tests.yaml, known-red.md and knowledge pack: a builder may change
    none of them (with harness known_red it could excuse its own red test), the fast-lane TRS writer only its TRS
    (`allow`). handoff*.md / design.md stay the sessions' own notes. Audit 2026-11-14 wiring: a file is guarded unless
    capabilities.may_write(role, its kind) (the knowledge pack has no kind: always guarded)."""
    C = capabilities
    kinds = {h: C.HARNESS, r.ws / p["trs"] if p.get("trs") else None: C.TRS, tdir / "tests.yaml": C.TESTS_YAML,
             tdir / "known-red.md": C.HARNESS_KNOWN_RED, tdir / "knowledge.md": None}
    fs = {Path(x) for x, kd in kinds.items() if x and not (kd and C.may_write(role, kd))}
    own = {Path(a).resolve() for a in allow if a}
    return sorted(x for x in fs if x.resolve() not in own)


def revert_paths(c, rev, files):
    """v0.27.1 (crew extras): put files back as they are at `rev` (a file that did not exist there is removed)."""
    for f in files:
        if sh(["git", "-C", str(c), "cat-file", "-e", f"{rev}:{f}"]).returncode == 0:
            git(c, "checkout", rev, "--", f, check=False)
        else:
            git(c, "rm", "-q", "-f", "--cached", "--ignore-unmatch", "--", f, check=False)
            try:
                (Path(c) / f).unlink()
            except OSError:
                pass


def _build_output(stdout, out):
    """The build / fetch part of a harness run: build.log plus the harness stdout before its test result line (the
    test output itself is never in it: test names with Timeout, "Connection refused" inside a test)."""
    pre = []
    for ln in (stdout or "").splitlines():
        if re.match(r"test \S+: (PASS|FAIL)\b", ln):
            break
        pre.append(ln)
    bl = Path(out, "build.log")
    return (bl.read_text(errors="replace") if bl.exists() else "") + "\n" + "\n".join(pre)


def net_failure(stdout, out):
    """v0.27.1 (audit #4/#20): the network / download failure lines of a run whose tests never ran, else ''.
    Audit review #2: compiler / build error lines are never network lines ("Compiling aeb/timeout_guard.cpp failed",
    "error: ... kTimeoutMs"), whatever words they contain."""
    if junit_fails(out) is not None:
        return ""                        # tests ran: a failure is a test failure, whatever its text says
    return "\n".join([ln for ln in _build_output(stdout, out).splitlines()
                      if not COMPILE_LINE.search(ln) and NET_FAIL.search(ln)][-15:])[:2000]


def env_failure(stdout, out):
    """v0.27.1 (audit #20): an environment failure of a red check (not the code's): a network / fetch failure, or no
    test result at all (no junit, no test count) with no build error in the output. '' = the code's failure."""
    net = net_failure(stdout, out)
    if net:
        return "network / download failure:\n" + net
    if junit_fails(out) is not None:
        return ""
    try:
        ran = json.loads(Path(out, "summary.json").read_text()).get("tests")
    except (OSError, ValueError, AttributeError):
        ran = None
    if ran:
        return ""                         # tests ran (a harness without junit): the code's failure
    log = _build_output(stdout, out) + "\n" + (Path(out, "test.log").read_text(errors="replace")
                                               if Path(out, "test.log").exists() else "")
    if any(BUILD_FAIL.search(ln) for ln in log.splitlines()):
        return ""                         # a compile / import error: the builder's job
    return "no test result (no junit, no test count, no build error):\n" + "\n".join((stdout or "").splitlines()[-20:])


TESTLINT = SCRIPTS / "testlint.py"


def testlint_gate(r, p, c, hy, tdir, files, stage):
    """v0.19: static test lint (no LLM). Returns the error report for the test writer, or None. limits.testlint:
    block (default) | warn (report only, for the reviewer) | off."""
    mode = LIM.get("testlint", "block")
    tp = hy.get("test_paths", [])
    files = [f for f in files if any(f.startswith(t) for t in tp) and (Path(c) / f).is_file()]
    eps = hy.get("entry_points") or []        # v0.23.12: TL-09 wiring tests (checked even with no changed file)
    if mode == "off" or not (files or eps) or not TESTLINT.exists():
        return None
    out = tdir / "evidence" / f"testlint-{stage}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    t = sh([sys.executable, str(TESTLINT), "--clone", str(c), "--stage", stage, "--ecu", p["ecu"], "--uc",
            str(r.uc_file), "--json", str(out), *(["--tests-yaml", str(tdir / "tests.yaml"), "--harness",
            str(harness_of(r, p))] if eps else []), "--files", *files])
    (tdir / "evidence" / f"testlint-{stage}.txt").write_text(t.stdout)
    errs = [ln for ln in t.stdout.splitlines() if ln.startswith("ERROR")]
    r.log(f"TL {p['key']}: testlint ({stage}) {'PASS' if not errs else f'{len(errs)} errors'}"
          + ("" if mode == "block" or not errs else " (warn mode: not blocking)"))
    if not errs or mode != "block":
        return None
    return ("the static test lint (testlint.py, no review session spent) found defects in your tests:\n"
            + "\n".join(errs[:30]) + "\nFix each against the real evidence (`xvbench.py samples <ECU>`, the sniffer, "
            "the trace library `traces.py path <REQ>`). If a finding is wrong (e.g. the text is exactly what the SWR "
            "demands and the builder has not written it yet), add `# testlint: ok TL-nn <reason>` on that line.")


def crew_again(r, p):
    r.save()
    return _crew(r, p)


def tracked(c):
    return set(git(c, "ls-files").splitlines())


BUILD_FAIL = re.compile(r"\bERROR: |no such (package|target)|FAILED TO BUILD|Build did NOT complete successfully|fatal error:|\berror: |undefined reference|"
                        r"ModuleNotFoundError|ImportError|SyntaxError|cannot find symbol|Unresolved reference|"
                        r"Compilation failed|CMake Error|build \S+: FAILED")


# audit review #2: a bare "timed? ?out" matched source names (timeout_guard.cpp, kTimeoutMs): only real network
# timeout phrases, and a plain "timed out" only next to a fetch / download / http / git word
_NET_WORDS = r"(?:fetch\w*|download\w*|https?|git|clone|pull|curl|wget|pip|registry|mirror|repository|socket|connect\w*|url)"
NET_FAIL = re.compile(r"connection timed out|i/o timeout|TLS handshake timeout|Read timed out|operation timed out|"
                      r"\b" + _NET_WORDS + r"\b[^\n]{0,80}\btimed out\b|\btimed out\b[^\n]{0,80}\b" + _NET_WORDS + r"\b|"
                      r"Temporary failure in name resolution|Could not resolve host|Connection (reset|refused)|"
                      r"Error downloading|Failed to fetch|curl: \(\d+\)|503 Service Unavailable", re.I)
# compiler / build error lines (never classed as network, whatever identifiers they name)
# (not "ERROR: " / "error: " alone: bazel "ERROR: ... fetch of repository ... timed out" and git "error: RPC failed;
# curl 56" are real network failures)
COMPILE_LINE = re.compile(r"^\s*Compiling\b|\.(?:c|cc|cpp|cxx|h|hh|hpp|rs|py|kt|java|go|ts)(?::\d+|\b[^\n]*\bfailed\b)|"
                          r"fatal error:|undefined reference|cannot find symbol|Compilation failed|SyntaxError|"
                          r"undeclared identifier|was not declared|no member named|has no attribute")


FOREIGN_KR = "Treat these as known red (excluded, reported to the repo owner)"


def junit_fails(out):
    """v0.23.24: failing test ids ("classname::name") of every junit*.xml under a harness out folder; None if no junit
    was written (a build failure, not a test failure)."""
    files = sorted(Path(out).rglob("junit*.xml")) if Path(out).exists() else []
    if not files:
        return None
    fails = set()
    for f in files:
        try:
            root = ET.parse(f).getroot()
        except (OSError, ET.ParseError):
            continue
        for tc in root.iter("testcase"):
            if any(x.tag in ("failure", "error") for x in tc) or tc.get("status") == "fail":
                fails.add(f"{tc.get('classname', '')}::{tc.get('name', '')}")
    return fails


def own_test_files(r, p, c, hy):
    """Test files this package added or changed (committed since the baseline, or uncommitted)."""
    base = r.st.get("runs", {}).get("baseline", {}).get(p["repo"], {}).get("sha")
    files = set(changed_files(c, "HEAD"))
    # audit review #1: files of this team's own feat/test commits since the repo baseline (other teams' integrated
    # tests are not its own; a review_base range lost the team's own earlier commits after a sync merge)
    if p.get("team"):
        files |= team_files(c, base, p["team"])
    elif base:           # (no team name: the package's own fork from nivi/<feature>)
        files |= set(git(c, "diff", "--name-only", f"{review_base(c, base, f'nivi/{r.feature}')}..HEAD",
                         check=False).splitlines())
    tp = hy.get("test_paths", [])
    return {f for f in files if any(f.startswith(t) for t in tp)}


def is_own(tid, own):
    # v0.25.2 (REQ-002 SCORE-COM: qnx::qnx_build was called "a test this team never touched" and known red was
    # recommended): the package's declared QNX build/boot steps are always its own; never foreign, never known red
    if str(tid).startswith("qnx::"):
        return True
    return any(Path(f).stem and Path(f).stem in tid for f in own)


def foreign_triage(r, p, c, hy, h, ps, out, rc, node, ask=True):
    """v0.23.24 (PO 2026-11-12: "a real team, no circles, no unnecessary tokens"): a red full check whose failures are
    all in tests the team never touched does not cost a builder session. Accepted known-red ids (harness `known_red`)
    are ignored; foreign-only failures get ONE scripted rerun (no tokens): green -> flaky, recorded, the check passes;
    still red -> the PO decides with the evidence (never another blind builder session). Returns (rc, note)."""
    k = p["key"]
    fails = junit_fails(out) if rc else set()
    if not rc or fails is None or not fails:
        return rc, ""
    accepted = set(hy.get("known_red") or []) | baseline_red(r, p)
    fails -= accepted
    if not fails:
        r.log(f"C4 {k}: only tests that are red at the baseline (or accepted known red) failed: green by the delta rule")
        return 0, ""
    own = own_test_files(r, p, c, hy)
    foreign = sorted(t for t in fails if not is_own(t, own))
    if len(foreign) < len(fails):          # the team's own tests fail too: the builder's job, with a clear list
        return rc, ("\nFailing tests that are NOT this package's (ignore them unless your change touches what they test): "
                    + ", ".join(foreign[:15])) if foreign else ""
    r.log(f"C4 {k}: {len(foreign)} failing test(s), none of them this package's: one scripted rerun, no agent "
          f"({', '.join(foreign[:4])}{' …' if len(foreign) > 4 else ''})")
    out2 = Path(str(out) + "-rerun")
    t2 = sh(harness_cmd(r, p, out2))
    f2 = (junit_fails(out2) or set()) - accepted if t2.returncode else set()
    if t2.returncode == 0 or (junit_fails(out2) is not None and not f2):
        ps.setdefault("flaky", [])
        ps["flaky"] = sorted(set(ps["flaky"]) | set(foreign))
        r.log(f"C4 {k}: FLAKY: the rerun is green; recorded for the repo owner: {', '.join(foreign[:6])}")
        return 0, ""
    own2 = [t for t in f2 if is_own(t, own)]
    if own2 or not ask:
        return 1, ("\nFailing tests that are NOT this package's (ignore them unless your change touches what they test): "
                   + ", ".join(sorted(f2 - set(own2))[:15]))
    same = set(f2) == set(foreign)
    at_base = baseline_check(r, p, set(foreign) | set(f2))
    ps["foreign_fails"] = sorted(set(foreign) | set(f2))
    r.save()
    raise Human(node, f"{k}: the full check is red only in tests this team never touched, twice "
                f"({'the same' if same else 'a different'} set: {'consistent' if same else 'flaky'}). Run 1: "
                f"{', '.join(foreign[:8])}{' …' if len(foreign) > 8 else ''}. Run 2: {', '.join(sorted(f2)[:8])}"
                f"{' …' if len(f2) > 8 else ''}. Logs: {out}, {out2}. "
                + (f"On the untouched BASELINE {len(at_base)} of them fail too: known red is recommended. " if at_base else
                   "They PASS on the baseline: this package's change may break them. " if at_base is not None else "")
                + "A builder session cannot fix tests it may not touch.",
                [FOREIGN_KR, "Give the builder 3 more Opus attempts", "Stop here"])


def _replace_known_red(text, ids):
    """Rewrite the `known_red:` block of a harness file (the rest of the file unchanged)."""
    lines, out, skip = text.splitlines(), [], False
    for ln in lines:
        if ln.startswith("known_red:"):
            out.append(yaml.safe_dump({"known_red": ids}, sort_keys=False).rstrip("\n"))
            skip = True
            continue
        if skip and (ln.startswith("- ") or ln.startswith("  - ")):
            continue
        skip = False
        out.append(ln)
    return "\n".join(out) + "\n"


def baseline_check(r, p, ids):
    """v0.23.24: the evidence that settled REQ-002 (2026-11-12): run the package harness on the BASELINE commit in a
    throw-away worktree (scripts, no tokens) and return which of `ids` fail there too, or None if it could not run."""
    c = clone_of(r, p)
    base = r.st.get("runs", {}).get("baseline", {}).get(p["repo"], {}).get("sha")
    if not base:
        return None
    wt = Path(tempfile.mkdtemp(prefix="nivi-basediag-"))
    out = r.dir / "crews" / tag_of(p) / f"baseline-diag-{dt.datetime.now().strftime('%H%M%S')}"
    try:
        if sh(["git", "-C", str(c), "worktree", "add", "--detach", str(wt / "wt"), base]).returncode:
            return None
        act("scripted circle diagnosis: the failing tests on the baseline commit", pkg=p["key"])
        sh([str(SCRIPTS / "harness.py"), "check", "--feature", r.feature, "--clone", str(wt / "wt"), "--harness",
            str(harness_of(r, p)), "--tag", "dev-baseline-diag", "--out", str(out)])
        f = junit_fails(out)
        return None if f is None else sorted(set(ids) & f)
    finally:
        sh(["git", "-C", str(c), "worktree", "remove", "--force", str(wt / "wt")])
        shutil.rmtree(wt, ignore_errors=True)
        img = yaml.safe_load(harness_of(r, p).read_text()).get("image")
        if img:               # rule: no leftover images (only the code layer was new; dependencies are cached layers)
            import diskguard
            diskguard.remove_image(f"xverse-tryout/{r.feature}/{img}:dev-baseline-diag")


def circle_check(r, p, c, hy, ps, out, rc, node):
    """v0.23.24 (PO 2026-11-12: "this analysis must run when we detect that a team moves in circles"): the same
    failing tests after two builder attempts in a row = a circle. Before a third session: scripted evidence (the same
    tests on the baseline commit, no tokens), then the PO decides on the board with it."""
    k = p["key"]
    fails = junit_fails(out) if rc else None
    if rc and fails is None:
        # v0.27.1 (audit #20): no junit (a build / load failure): the same build errors twice are a circle too
        log = "\n".join(Path(out, n).read_text(errors="replace") for n in ("build.log", "test.log") if Path(out, n).exists())
        errs = sorted({re.sub(r"\d+", "N", ln.strip())[:300] for ln in log.splitlines() if BUILD_FAIL.search(ln)})
        if not errs:
            ps.pop("fail_sig", None)
            ps.pop("fail_repeats", None)
            return
        sig = "b:" + hashlib.sha1("\n".join(errs).encode()).hexdigest()[:10]
        ps["fail_repeats"] = ps.get("fail_repeats", 0) + 1 if sig == ps.get("fail_sig") else 0
        ps["fail_sig"], ps["fail_ids"] = sig, []
        if ps["fail_repeats"] < 1:
            return
        ps["fail_repeats"] = 0
        r.log(f"C4 {k}: CIRCLE: the same build errors after two builder attempts (no test ran)")
        r.save()
        raise Human(node, f"{k}: moving in circles: the same build / load errors after two builder attempts (no test "
                    f"ran, no junit). " + (f"The builder says it is blocked: {str(ps.get('last_blocked'))[:300]}. "
                                           if ps.get("last_blocked") else "")
                    + "Errors: " + " | ".join(errs[:6]) + f". Log: {out}",
                    (["Add these paths to the package's owned paths"] if ps.get("needs_paths") else [])
                    + ["Give the builder 3 more Opus attempts", "Stop here"])
    if not fails:
        ps.pop("fail_sig", None)
        ps.pop("fail_repeats", None)
        return
    fails -= set(hy.get("known_red") or []) | baseline_red(r, p)
    if not fails:
        return
    sig = hashlib.sha1("\n".join(sorted(fails)).encode()).hexdigest()[:10]
    prev = set(ps.get("fail_ids") or [])
    overlap = len(prev & fails) / max(1, len(fails)) if prev else 0
    ps["fail_repeats"] = ps.get("fail_repeats", 0) + 1 if (sig == ps.get("fail_sig") or overlap >= 0.6) else 0
    ps["fail_sig"], ps["fail_ids"] = sig, sorted(fails)
    if ps["fail_repeats"] < 1:
        return
    r.log(f"C4 {k}: CIRCLE: the same failing tests after two builder attempts ({len(fails)}); scripted diagnosis on "
          f"the baseline, no agent")
    own = own_test_files(r, p, c, hy)
    mine = sorted(t for t in fails if is_own(t, own))
    # v0.24.2: the team's own (new) tests do not exist at the baseline; a run there "passes" them by not running
    # them (REQ-002 XV-STUDIO ITC-15/16: "they PASS on the baseline" was false evidence)
    foreign = set(fails) - set(mine)
    at_base = baseline_check(r, p, foreign) if foreign else []
    ps["foreign_fails"] = sorted(at_base or [])
    ps["fail_repeats"] = 0
    r.save()
    opts = ([FOREIGN_KR] if at_base else []) + (["Add these paths to the package's owned paths"]
            if ps.get("needs_paths") else []) + ["Give the builder 3 more Opus attempts", "Stop here"]
    raise Human(node, f"{k}: moving in circles: the same {len(fails)} test(s) failed after two builder attempts. "
                + (f"Scripted diagnosis: {len(at_base)} of them fail on the untouched BASELINE too (not this team's "
                   f"fault; known red is recommended): {', '.join(at_base[:8])}{' …' if len(at_base) > 8 else ''}. "
                   if at_base else
                   (f"Scripted diagnosis: the {len(foreign)} other test(s) PASS on the baseline, so this package's "
                    "change breaks them. " if foreign else "")
                   if at_base is not None else "The baseline diagnosis could not run. ")
                + (f"{len(mine)} of them are this team's own new tests (not at the baseline: the team must make them "
                   "pass). " if mine else "")
                + (f"The builder says it is blocked: {str(ps.get('last_blocked'))[:300]}. " if ps.get("last_blocked") else "")
                + "Failing: "
                + ", ".join(sorted(fails)[:8]) + (" …" if len(fails) > 8 else "") + f". Log: {out}",
                opts)


def junit_cases(path):
    """{testcase name: failed?} of a junit file ({} if missing)."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return {}
    out = {}
    for tc in root.iter("testcase"):
        n = tc.get("name", "")
        out[n] = out.get(n, False) or any(x.tag in ("failure", "error") for x in tc) or tc.get("status") == "fail"
    return out


def freeze_gate(r, p, c, hy, ps, out, tdir):
    """v0.13 scripted gate before tests are frozen for the builder (no LLM). Defects in frozen tests cost REQ-001 18
    blocked builder sessions; these three are caught here instead: (1) every harness-level test named in tests.yaml
    really ran (names match junit), (2) no test that passed at baseline fails now, (3) static analysis is clean on
    the test commit (C++ CMake repos). Returns the feedback for the test writer, or None."""
    run = junit_cases(Path(out) / "junit.xml")
    if not run:
        return None                       # no junit (unusual harness): keep the old behaviour
    try:
        ty = yaml.safe_load((tdir / "tests.yaml").read_text()) or []
    except (OSError, yaml.YAMLError):
        ty = []
    names = [str(x.get("name")) for x in ty if isinstance(x, dict) and x.get("name")
             and str(x.get("level", "SWE.4")).startswith("SWE.4")]
    hit = lambda n: any(n == j or n in j for j in run)
    missing = [n for n in names if not hit(n)]
    if missing:
        return (f"tests.yaml names that did not run in the harness (names must match the junit test names exactly; "
                f"pytest: no parametrize): {missing[:12]}. Ran: {sorted(run)[:20]}")
    base = junit_cases(r.dir / "baseline" / p["repo"].replace("/", "-") / "junit.xml")
    broken = sorted(n for n, f in run.items() if f and base.get(n) is False and not any(m in n for m in names))
    if broken:
        return f"tests that passed at baseline now fail (your change broke them; keep existing tests green): {broken[:12]}"
    if (hy.get("static") or {}).get("kind") == "cpp-cmake":
        bsha = r.st.get("runs", {}).get("baseline", {}).get(p["repo"], {}).get("sha")
        if bsha:
            sa_out = tdir / "evidence" / "static-analysis" / f"tests-{ps['tests_round']}"
            sa = sh([str(SCRIPTS / "harness.py"), "sa", "--feature", r.feature, "--clone", str(c), "--harness",
                     str(harness_of(r, p)), "--base", review_base(c, bsha, f"nivi/{r.feature}"),   # v0.27.1 (audit #25)
                     "--out", str(sa_out)])
            if sa.returncode == 1:
                return ("static analysis finds blocking errors in the code you committed (tests + skeleton); frozen "
                        "tests must be clean (C++ headers .hpp, streams not printf, NOLINT(check) with a reason):\n"
                        + (sa_out / "static-analysis.md").read_text()[-2500:])
    return None


def red_without_build(stdout, out):
    """The harness tail when the red failure is a build / load failure instead of failing assertions, else ''."""
    log = "\n".join(Path(out, n).read_text(errors="replace") for n in ("build.log", "test.log") if Path(out, n).exists())
    try:
        ran = json.loads(Path(out, "summary.json").read_text()).get("tests")
    except (OSError, ValueError):
        ran = None
    hits = [l for l in (stdout + "\n" + log).splitlines() if BUILD_FAIL.search(l)]
    if hits or not ran:
        return "\n".join((hits or stdout.splitlines())[-25:])[:3000]
    return ""


def changed_files(c, rev):
    out = git(c, "diff", "--name-only", rev).splitlines() + git(c, "ls-files", "--others", "--exclude-standard").splitlines()
    return sorted(set(f for f in out if f))


GUIDES = HOME / "knowledge" / "guides"
QNX_GUIDE = GUIDES / "11-qnx-stacks-build-run.md"


def stack_cards(r, p, hy):
    """v0.24.5/6 (PO 2026-11-13): stack knowledge cards (the PO's proven references, distilled; stack layer only, the
    connection layer is Studio's, guide 09) chosen by the package's stack, so a team reads only its own stacks."""
    try:
        text = harness_of(r, p).read_text().lower()
    except (OSError, AttributeError, TypeError):
        text = ""
    text += " " + " ".join(str(p.get(k, "")) for k in ("ecu", "team", "repo")).lower()
    qnx = is_qnx_package(r, p, hy)
    out = []
    if qnx:
        out.append((QNX_GUIDE, "QNX stacks: local-SDP build, packaging every NEEDED library, /tmp_discovery, QNX app "
                    "rules, twin vs Pi"))
    if qnx or any(k in text for k in ("someip", "vsomeip", "score", "capi")):
        out.append((GUIDES / "12-someip-across-stacks.md", "SOME/IP + vsomeip silent failures, what the contract must "
                    "state"))
    if "score" in text:
        out.append((GUIDES / "13-score-on-linux.md", "S-CORE ECU on Linux: build, versions, entrypoint, the no-QNX "
                    "fallback"))
    out.append((GUIDES / "14-build-hygiene.md", "build and container hygiene for every stack"))
    return out


def is_qnx_package(r, p, hy):
    """v0.24.5 (PO 2026-11-13: "put the knowledge I already have for all stacks into the factory"): a package that
    builds for or runs on QNX gets guide 11 in its knowledge pack (REQ-002 re-learnt F-Q1..F-Q5 without it)."""
    if any(k in hy for k in ("qnx_build", "qnx_boot")):
        return True
    try:
        text = harness_of(r, p).read_text().lower()
    except (OSError, AttributeError, TypeError):
        text = ""
    return "qnx" in text or "qnx" in str(p.get("ecu", "")).lower()


KNOWLEDGE_BUDGET_KB = 40      # factory guides a team is told to read; beyond this the pack says OVER BUDGET and logs it


def pack_budget(paths):
    """Context budget (2026-11-14): total KB of the factory guides a pack lists (globs expanded), and the list of
    files over the per-file cap. Every guide a team reads is re-read on every later turn of its session."""
    import glob
    total, over = 0, []
    for g in paths:
        for f in glob.glob(str(g)):
            try:
                n = Path(f).stat().st_size
            except OSError:
                continue
            total += n
            if n > GUIDE_CAP_KB * 1024:
                over.append(f"{Path(f).name} {n // 1024} KB")
    kb = total // 1024
    if kb > KNOWLEDGE_BUDGET_KB:
        over.insert(0, f"total {kb} KB")
    return kb, ", ".join(over)


KB_SCORE = re.compile(r"  \(score [0-9.]+, [a-z-]+\)")
GUIDE_CAP_KB = 14             # per guide; knowledge_lint.py enforces it on the repo


def knowledge_pack(r, p, c, hy, tdir):
    lines = [f"# Knowledge pack: {p['key']}", "", f"For {r.req}. Read this, the TRS and the contract; "
             "query the KB only for what is missing.", "", "| Item | Path |", "|---|---|",
             f"| TRS | {r.ws / p['trs']} |", f"| Contract | {r.ws / '10-teams/interface-contract.yaml'} |",
             f"| Architecture | {r.ws / '10-teams/swe2-architecture.md'} |", f"| Clone | {c} |",
             f"| Harness | {harness_of(r, p)} |", f"| Owned paths | {', '.join(p['owned_paths'])} |",
             f"| Test paths | {', '.join(hy.get('test_paths', []))} |", ""]
    lines.append("Read first:")
    for k in hy.get("knowledge", []):
        lines.append(f"- {Path(k).expanduser() if k.startswith('~') else c / k}")
    for g, why in stack_cards(r, p, hy):
        lines.append(f"- {g} ({why})")
    reads = [Path(k).expanduser() for k in hy.get("knowledge", []) if k.startswith("~")] + [g for g, _ in stack_cards(r, p, hy)]
    kb_total, over = pack_budget(reads)
    lines.append(f"\nFactory knowledge to read: {kb_total} KB (budget {KNOWLEDGE_BUDGET_KB} KB per package)"
                 + (f" — OVER BUDGET: {over}" if over else "") + ". Read only the sections your SWRs need.")
    if over:
        r.log(f"KNOWLEDGE BUDGET {p['key']}: {kb_total} KB > {KNOWLEDGE_BUDGET_KB} KB ({over})")
    trs = uc_tools.parse(r.ws / p["trs"])
    queries = [b["title"] for b in trs["blocks"] if b["kind"] == "SWR"][:4]
    seen = set()     # context budget: one line per source document, best hit only, across all queries
    for q in queries:
        o = sh(["xverse-kb", "query", q, "-k", "3"], timeout=120).stdout
        hits = [(t, u) for t, u in re.findall(r"^### \[\d\] (.*?)\n(url: .*?)\n", o, re.M) if u not in seen]
        seen.update(u for _, u in hits)
        if hits:
            lines += ["", f"## KB: {q}"] + [f"- {KB_SCORE.sub('', t)[:140]} — {u}" for t, u in hits]
    if p["team"].startswith("SCORE"):
        o = sh(["score-kb", "query", p["team"].replace("SCORE-", "") + " " + (queries[0] if queries else ""), "-k", "3"],
               timeout=120).stdout
        lines += ["", "## S-CORE KB"] + [f"- {t[:160]} — {u}" for t, u in re.findall(r"^### \[\d\] (.*?)\n(url: .*?)\n", o, re.M)]
    smp = bench_samples(p)
    if smp:     # v0.17: the real stack, so the tests are not written blind (PR-003)
        lines += ["", "## Real evidence of this ECU on the live X-Verse (v0.17)", f"- samples: {smp} (xvbench.py samples "
                  f"{p['ecu']}; skill {ECU_BENCH_SKILL})"]
    (tdir / "knowledge.md").write_text("\n".join(lines) + "\n")


BACK_TO_TESTS = "Back to the test writer"


def post_team_question(r, h, p):
    """v0.23.14 (PO 2026-11-12): a team (crew) question is posted at once, per team, for the PO to answer on the board;
    the other teams keep working. Never decided by the autonomous policy."""
    opts = list(h.options)
    phase = r.st.get("packages", {}).get(p["key"], {}).get("phase")
    # v0.27.1 (audit #14): not on a requirement-gap node (Fast lane ...): there the test writer cannot add the SWR
    # and the answer left the gap state behind
    if phase in ("build", "review") and BACK_TO_TESTS not in opts \
            and not any(o.startswith(("Give the test writer", "Fast lane")) for o in opts):
        opts.insert(max(0, len(opts) - 1) if opts and opts[-1].startswith("Stop") else len(opts), BACK_TO_TESTS)
    with LOCK:
        r.st.setdefault("team_questions", {})[h.node] = {"node": h.node, "pkg": p["key"], "question": h.question,
                                                          "options": opts, "effects": {o: option_effect(o) for o in opts},
                                                          "context": h.context, "at": now()}
        r.save()
    r.log(f"TEAM QUESTION {h.node}: {h.question}")
    threading.Thread(target=advise, args=(r, h, p), daemon=True).start()


OPTION_EFFECTS = (
    ("Give the test writer", "the TEST WRITER runs next (up to 3 more rounds) and fixes or adds tests; then the builder "
                             "and the code review run again"),
    (BACK_TO_TESTS, "the TEST WRITER runs next (only test files); the builder's work is kept and continues after it"),
    ("Accept the tests", "the tests are frozen as they are (PO ownership); the BUILDER/code review go on without test changes"),
    ("Accept the code", "the package is DONE as it is (PO ownership); no more sessions"),
    ("Give the builder", "the BUILDER runs next on Opus (3 more attempts; it may NOT change test files)"),
    ("Add these paths", "the files the builder asked for become the package's owned paths; the BUILDER runs again"),
    ("Retry", "the same step runs again unchanged (use after an environment fix)"),
    ("Run the check again", "only the harness check runs again on the current code, NO builder session (use after a "
                            "harness fix)"),
    ("I fixed the environment", "the harness check runs again, NO builder session; the same environment result comes "
                                "straight back to you"),
    (FOREIGN_KR, "the listed tests are excluded from this package's check (known red, listed for the repo owner at "
                 "delivery); the check runs again at once, NO builder session"),
    ("Stop", "this team stops; the other teams go on; Phase B halts when they finish"))


def option_effect(o):
    """v0.23.21: what an answer makes happen (who runs next), shown on the board and to the advisor so an own answer
    is attached to the option that routes to the right role."""
    return next((e for k_, e in OPTION_EFFECTS if o.startswith(k_)), "")


def advise(r, h, p):
    """v0.23.15: a read-only advisor session explains why the team is stuck and proposes answers (each mapped to one
    of the question's options plus an instruction for the team), shown with the question on the board."""
    k, tdir = p["key"], r.ws / "10-teams" / p["key"]
    ev = [ln for ln in (r.dir / "events.log").read_text(errors="replace").splitlines() if k in ln][-30:]
    tq = (r.st.get("team_questions") or {}).get(h.node) or {}
    opts = tq.get("options") or h.options
    q = (f"Team question for {k}:\n{h.question}\nOptions and what each makes happen (an instruction only reaches the "
         f"role its option runs: test fixes need a test-writer option):\n"
         + "\n".join(f"- {o}: {option_effect(o)}" for o in opts) + f"\nContext: {str(h.context)[:1500]}\n\n"
         f"Team folder: {tdir} (handoff.md, reviews/, tests.yaml, harness.yaml, TRS-*.md, design.md, po-decision-*.md).\n"
         f"All packages and owned paths: {r.ws / '10-teams/packages.yaml'}. Agent results: {r.dir / 'logs'}/NNN-*.out.json.\n"
         f"Clone: {clone_of(r, p)}.\nLast events of this team:\n" + "\n".join(ev))
    try:
        res = r.llm("team-advisor", "sonnet", "team-advice", q, cwd=r.ws, add_dirs=[r.root, r.dir], read_only=True,
                    attempt=1, package=k)
        sug = [x for x in res.get("suggestions") or [] if isinstance(x, dict) and x.get("base") in opts][:3]
        adv = {"cause": res.get("cause"), "diagnosis": str(res.get("diagnosis") or res.get("summary") or "")[:1200],
               "conductor_fix": str(res.get("conductor_fix") or "")[:800], "recommended": res.get("recommended"),
               "suggestions": [{"label": str(x.get("label"))[:60], "base": x["base"], "instruction": str(x.get("instruction") or "")[:800],
                                "why": str(x.get("why") or "")[:300]} for x in sug], "at": now()}
    except Exception as e:  # noqa: BLE001  (budget stop, session error: the question stays answerable)
        adv = {"error": f"no advice: {str(e)[:300]}", "at": now()}
    with LOCK:
        tq = (r.st.get("team_questions") or {}).get(h.node)
        if tq is not None and not tq.get("decided"):
            tq["advice"] = adv
            r.save()
    r.log(f"TEAM ADVICE {h.node}: {adv.get('cause') or ''} · recommended: {adv.get('recommended') or adv.get('error')}")


def team_answers(r):
    """v0.23.14: answers the PO gave on the board (`.phaseb/inbox/*.json`, written by nivi-board or `phaseb.py answer`).
    Returns {node: choice} for open team questions; invalid or stale files are dropped."""
    out, ib = {}, r.dir / "inbox"
    for f in sorted(ib.glob("*.json")) if ib.exists() else []:
        try:
            a = json.loads(f.read_text())
        except (ValueError, OSError):
            f.unlink(missing_ok=True)
            continue
        q = (r.st.get("team_questions") or {}).get(a.get("node"))
        f.unlink(missing_ok=True)
        if not q or q.get("decided") or a.get("choice") not in q["options"]:
            continue
        ins = str(a.get("instruction") or "").strip()[:3000]
        with LOCK:
            q.update(decided=a["choice"], by=a.get("by") or "PO", decided_at=now(), instruction=ins or None,
                     label=a.get("label"))
            if not a["choice"].startswith("Stop"):
                r.st["decisions"][a["node"]] = a["choice"]
            if ins:      # v0.23.15: the PO's own answer: recorded in the team folder and given to the team as rework
                f = r.ws / "10-teams" / q["pkg"] / f"po-decision-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
                f.write_text(f"# PO decision ({now()}, {a.get('by') or 'PO'} on the board)\n\nQuestion: {q['question']}\n\n"
                             f"Answer: {a.get('label') or a['choice']} (applied as: {a['choice']})\n\n{ins}\n")
                r.st["packages"].setdefault(q["pkg"], {})["po_note"] = f"{ins} (recorded in {f})"
            else:
                r.st["packages"].setdefault(q["pkg"], {}).pop("po_note", None)   # a plain answer replaces an older note
            r.save()
        r.log(f"TEAM DECISION {a['node']} -> {a.get('label') or a['choice']} ({a.get('by') or 'PO'} on the board)"
              + (f": {ins[:200]}" if ins else ""))
        out[a["node"]] = a["choice"]
    return out


def step_crews(r):
    pk = in_stage(r)
    todo = [p for p in pk if r.st["packages"].get(p["key"], {}).get("phase") != "done"]
    humans, errors = [], []
    # v0.27.1 (audit #19): an undecided question of a previous process survives the restart: its team stays parked
    # (no crew session re-runs the expensive steps just to ask it again) until the PO answers it on the board; a
    # question the PO answered with `decide` (run-level stop) is marked decided and its crew runs with the answer
    tq, parked = r.st.get("team_questions") or {}, {}
    for p in todo:
        q = tq.get(f"crew:{p['key']}")
        if q and not q.get("decided"):
            if f"crew:{p['key']}" in r.st["decisions"]:
                q.update(decided=r.st["decisions"][q["node"]], by="PO (decide)", decided_at=now())
            else:
                parked[q["node"]] = p
                r.log(f"TEAM QUESTION {q['node']} still open from the previous run: the team waits for the answer")
    r.st["team_questions"] = {k: v for k, v in tq.items() if v.get("decided") or k in parked}
    stopped = []
    ints = {}       # v0.23.22: early integrations run beside the crews (a 30-min build blocked answers and free slots)
    with cf.ThreadPoolExecutor(max_workers=max(1, LIM.get("parallel_crews", 2))) as ex, \
            cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="early-int") as ei:
        futs = {ex.submit(crew, r, p): p for p in todo if f"crew:{p['key']}" not in parked}
        while futs or parked or ints:
            for f in [f for f in ints if f.done()]:
                key = ints.pop(f)
                try:
                    for k in f.result():
                        q = next(x for x in pk if x["key"] == k)
                        futs[ex.submit(crew, r, q)] = q
                except Human as h:
                    humans.append(h)
                except Exception as e:  # noqa: BLE001
                    r.log(f"B11 early integration after {key}: skipped ({e}); B11 integrates as before")
            for node, ch in team_answers(r).items():       # v0.23.14: the PO answered a team question on the board
                p = parked.pop(node, None)
                if p is None:
                    continue
                if ch.startswith("Stop"):
                    stopped.append((node, p))
                else:
                    futs[ex.submit(crew, r, p)] = p
            if not futs:
                if not parked and not ints:
                    break
                time.sleep(2)     # answers are picked up within 2 s
                continue
            dn, _ = cf.wait(list(futs), timeout=10, return_when=cf.FIRST_COMPLETED)
            for f in dn:
                p = futs.pop(f)
                try:
                    f.result()
                except Human as h:
                    if h.node.startswith("crew:"):
                        parked[h.node] = p
                        post_team_question(r, h, p)
                    else:
                        humans.append(h)
                    continue
                except Exception as e:  # noqa: BLE001
                    # v0.23.21: a crash of one team (git error, factory bug) parks that team with a question instead
                    # of ending Phase B for every team once the others finish
                    tb = r.dir / f"crash-{p['key'].replace('/', '_')}-{dt.datetime.now().strftime('%H%M%S')}.txt"
                    tb.write_text(traceback.format_exc())
                    r.log(f"CREW ERROR {p['key']}: {str(e)[:300]} (traceback {tb})")
                    node = f"crew:{p['key']}"
                    parked[node] = p
                    post_team_question(r, Human(node, f"{p['key']}: the factory step crashed: {str(e)[:400]}. "
                                                f"Traceback: {tb}. Fix the cause (or ask the conductor), then Retry.",
                                                ["Retry", "Stop here"]), p)
                    continue
                if r.st["packages"].get(p["key"], {}).get("phase") == "done" and not humans and not errors:
                    ints[ei.submit(early_integration, r, p["key"])] = p["key"]   # v0.19.11, in its own thread
            if (humans or errors) and not futs and not ints:
                break                                   # a run-level stop: do not keep waiting for team answers
    r.save()
    if errors:
        raise RuntimeError("\n".join(errors))
    if humans:
        raise humans[0]
    for node, p in list(parked.items()) + stopped:  # only with a run-level stop or a team "Stop here"
        q = r.st["team_questions"].get(node) or {}
        raise Human(node, q.get("question") or f"{p['key']}: stopped by the PO", q.get("options") or ["Stop here"],
                    q.get("context") or "")
    return DONE


# ── integration (SWE.5 / SWE.6) with a replayable bundle

def run_id(sha):
    return dt.datetime.now().strftime("%Y%m%d-%H%M") + "-" + sha[:7]


def b11_qnx_image(r, repo, clone, hy, art, out):
    """v0.28.2 (REQ-002 B14 2026-11-14: CR-004's major fix and CR-005's option never reached the QNX image; B11 ran only
    the consumer's unit tests and the conductor rebuilt the image by hand): a repo whose harness boots a QNX image
    from another package's archive (`qnx_boot.archive`, IF-01) gets the image REBUILT and booted (qnx_check.qnx_boot:
    ctl.sh build into the clone's build/ = what hpc_release.py releases) whenever the archive digest differs from the
    one the last B11 image was built from. Returns 0 (built + healthy, or nothing to do) or 1 (FAIL)."""
    if not (hy.get("qnx_boot") and art):
        return 0
    done = (r.st.get("qnx_image") or {}).get(repo) or {}
    if done.get("artifact") == art and done.get("pass"):
        return 0
    if sh(["docker", "ps", "-q", "--filter", "name=^hpc-qnx-runner$"]).stdout.strip():
        r.log(f"B11 {repo}: QNX image NOT rebuilt: a runner container is up (the X-Verse card runs); stop it and Retry")
        return 1
    import qnx_check
    r.log(f"B11 {repo}: input archive {art[:12]} differs from the last B11 image: rebuilds + boots the QNX image")
    rc = qnx_check.run_all(r.feature, clone, {"qnx_boot": hy["qnx_boot"]}, out)
    with LOCK:
        r.st.setdefault("qnx_image", {})[repo] = {"artifact": art, "pass": rc == 0, "at": now()}
    r.log(f"B11 {repo}: QNX image from archive {art[:12]}: {'PASS (built, healthy)' if rc == 0 else 'FAIL (see qnx-boot.log)'}")
    return rc


def integrate_repo(r, repo, early=False):
    """Merge the repo's package branches into nivi/<feature> and run the integration harness (B11, SWE.5/SWE.6).
    v0.19.11: a run of the same merged commit is reused (early integration during B5, PO improvement 2).
    Returns (pass, bundle, log)."""
    pk = [p for p in in_stage(r) if p["repo"] == repo]
    c, h = clone_of(r, pk[0]), harness_of(r, pk[0])
    with LOCK:
        lk = REPO_LOCKS.setdefault(repo, threading.Lock())
    with lk:
        git(c, "checkout", f"nivi/{r.feature}")
        for p in pk:
            m = sh(["git", "-C", str(c), "-c", "user.name=NIVI Factory", "-c", "user.email=nivi-factory@localhost",
                    "merge", "--no-ff", "-m", f"integrate {p['key']} [NIVI {r.req}]", r.st["packages"][p["key"]]["branch"]])
            if m.returncode:
                git(c, "merge", "--abort", check=False)
                raise Human("B11-merge", f"Merge conflict integrating {p['key']} into nivi/{r.feature}.",
                            ["Retry", "Stop here"], m.stdout[-1500:])
        sha = git(c, "rev-parse", "HEAD")
        done = (r.st.get("early_integration") or {}).get(repo) or {}
        art = input_artifact(r, h)
        if not early and done.get("sha") == sha and art is not None and done.get("artifact") != art:
            # P-005 (REQ-002 CR-004): another package's exported artefact this repo builds from (IF-01 archive) changed
            # since the early run: integrate again instead of reusing a run of the old artefact
            r.log(f"B11 integration {repo}: input artefact changed since the early run {done['run']}: integrates again")
            with LOCK:
                r.st["early_integration"].pop(repo, None)
            done = {}
        if not early and done.get("sha") == sha:
            # v0.27.1 (audit #1): a PASS is reused; a FAIL only once (B11 routes it), then it is dropped, so a Retry
            # (environment fixed) integrates again instead of reusing the same FAIL for ever
            if not done["pass"]:
                with LOCK:
                    r.st["early_integration"].pop(repo, None)
            r.log(f"B11 integration {repo}: reused the early integration run {done['run']} of the same commit "
                  f"({'PASS' if done['pass'] else 'FAIL, used once: a Retry integrates again'})")
            b = r.ws / "20-ecu-integration" / "runs" / done["run"]
            if done["pass"] and art and b11_qnx_image(r, repo, c, yaml.safe_load(h.read_text()) or {}, art, b / "results"):
                return False, b, "QNX image rebuild from the new input archive failed (qnx-boot.log)"
            return done["pass"], b, done.get("log", "")
        rid = run_id(sha)
        b = r.ws / "20-ecu-integration" / "runs" / rid
        (b / "results").mkdir(parents=True, exist_ok=True)
        hy = yaml.safe_load(h.read_text())
        tag = sha[:12]
        # v0.19.3: one call; incremental (warm Bazel cache) for harnesses with a mount-mode check, full build otherwise
        also = owned_bazel_targets(c, hy, pk)
        if also:
            r.log(f"B11 {repo}: also builds the teams' owned Bazel packages: {' '.join(also)}")
        t = sh([str(SCRIPTS / "harness.py"), "integrate", "--feature", r.feature, "--clone", str(c), "--harness",
                str(h), "--tag", tag, "--out", str(b / "results"), *(["--also", *also] if also else [])])
    img = f"xverse-tryout/{r.feature}/{hy['image']}"
    rc_b, left_b = delta_rc(r, pk[0], hy, b / "results", t.returncode)     # v0.24: delta to the baseline
    if t.returncode and rc_b == 0:
        r.log(f"B11 {repo}: only tests red at the baseline failed: green by the delta rule")
    if rc_b == 0:
        rc_b = b11_qnx_image(r, repo, c, hy, art, b / "results")
    t = subprocess.CompletedProcess(t.args, rc_b, t.stdout, t.stderr)
    if t.returncode == 0:
        sh(["docker", "tag", f"{img}:{tag}", f"{img}:integrated"])
    digest = sh(["docker", "image", "inspect", "--format", "{{.Id}}", f"{img}:{tag}"]).stdout.strip()
    write_bundle(r, b, rid, "integration", [{"repo": repo, "clone": str(c), "branch": f"nivi/{r.feature}",
                                             "sha": sha, "image": f"{img}:{tag}", "image_id": digest,
                                             "harness": str(h)}], pk, t.returncode == 0)
    ok = t.returncode == 0
    with LOCK:
        r.st["runs"].setdefault("integration", []).append({"run": rid, "repo": repo, "pass": ok, "sha": sha,   # v0.27.1 (#8)
                                                           **({"early": True} if early else {})})
        if early:
            r.st.setdefault("early_integration", {})[repo] = {"sha": sha, "run": rid, "pass": ok, "artifact": art,
                                                              "log": t.stdout[-4000:]}
    r.log(f"B11 integration {repo} {rid}{' (early, during B5)' if early else ''}: {'PASS' if ok else 'FAIL'}")
    return ok, b, t.stdout[-4000:]


def input_artifact(r, h):
    """P-005: digest (sha256) of the newest input artefact the harness builds from (`qnx_boot.archive` glob in the
    feature's .qnx-artifacts, IF-01), or None. Part of the B11 reuse key of an early integration run."""
    try:
        spec = (yaml.safe_load(Path(h).read_text()) or {}).get("qnx_boot") or {}
    except (OSError, yaml.YAMLError):
        return None
    if not spec.get("archive"):
        return None
    d = nivi_paths.TRYOUT / r.feature / ".qnx-artifacts"
    arts = sorted(d.glob(spec["archive"]), key=lambda p: p.stat().st_mtime) if d.is_dir() else []
    if not arts:
        return None
    import hashlib as _h
    m = _h.sha256()
    with open(arts[-1], "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            m.update(blk)
    return m.hexdigest()


def early_integration(r, done_key):
    """v0.19.11 (PO improvement 2): when every package of a repo is done, integrate that repo now, while other ECUs'
    crews still run. Returns the package keys a FAIL was routed back to (their crews restart at once)."""
    if not LIM.get("early_integration", True):
        return []
    repo = next(p["repo"] for p in in_stage(r) if p["key"] == done_key)
    pk = [p for p in in_stage(r) if p["repo"] == repo]
    if any(r.st["packages"].get(p["key"], {}).get("phase") != "done" for p in pk):
        return []
    ok, b, log = integrate_repo(r, repo, early=True)
    if ok:
        for e in sorted({p["ecu"] for p in pk}):
            r.log(f"B11 early feedback {e}: integration of {repo} PASS while other ECUs build")
        return []
    loop = r.st["loops"].get("integration", 0)
    if loop >= LIM.get("integration_loops", 2):
        return []                                  # B11 asks the PO with the usual node
    q = (f"integration run failed. Bundle: {b} (manifest.yaml, tests.yaml, results/). Packages: "
         f"{r.ws / '10-teams/packages.yaml'}. Log tail:\n{log[-3000:]}\nReturn the analysis as your answer and "
         "put cause / package / swr in the NIVI-RESULT JSON.")
    res = r.llm("test-analyst", "sonnet", "failure-routing", q, cwd=r.ws, add_dirs=[r.root, r.dir], read_only=True,
                attempt=1)
    (b / "failure-analysis.md").write_text(res.get("text", ""))
    key = res.get("package")
    if res.get("cause") != "package" or key not in {p["key"] for p in pk}:
        return []                                  # not one package of this repo: B11 routes it as before
    with LOCK:
        reset_package(r.st["packages"][key], **{"phase": "build", "tier": "opus", "feedback":
                      f"early integration failure routed to this package: {b / 'failure-analysis.md'}"})
        r.st["loops"]["integration"] = loop + 1
    r.log(f"B11 early feedback: {repo} integration FAIL routed back to {key} (its crew restarts now)")
    r.save()
    return [key]


def step_integration(r):
    loop = r.st["loops"].setdefault("integration", 0)
    for repo in sorted({p["repo"] for p in in_stage(r)}):
        pk = [p for p in in_stage(r) if p["repo"] == repo]
        ok, b, log = integrate_repo(r, repo)
        rid = b.name
        for e in sorted({p["ecu"] for p in pk}):     # company flow: the ECU's automatic sign-off (no human, no LLM)
            r.st.setdefault("ecu_signoff", {})[e] = {"pass": ok, "run": rid, "repo": repo, "at": now()}
            r.log(f"B11 ECU sign-off {e}: {'PASS' if ok else 'FAIL'} (all its team tests in the integrated image)")
        if not ok:
            route_failure(r, "integration", b, log, loop)
    r.save()
    return DONE


def write_bundle(r, b, rid, kind, repos, pk, passed):
    tests = []
    for p in pk:
        tf = team_dir(r, p) / "tests.yaml"
        if tf.exists():
            tests += yaml.safe_load(tf.read_text()) or []
    (b / "manifest.yaml").write_text(yaml.safe_dump({
        "run": rid, "kind": kind, "request": r.req, "feature": r.feature, "uc": r.uc_file.name,
        "baseline_req": r.st.get("baseline_req"), "created": now(), "verdict": "pass" if passed else "fail",
        "factory": (HOME / "VERSION").read_text().strip(),
        "repos": repos, "network": "none (unit/integration) or internal compose network (system)"}, sort_keys=False))
    (b / "tests.yaml").write_text(yaml.safe_dump(tests, sort_keys=False))
    (b / "replay.sh").write_text(f"""#!/usr/bin/env bash
# Replay of NIVI run {rid} ({kind}). Rebuilds from the recorded commits in a fresh clone; no LLM involved.
#   ./replay.sh [--dry-run]
exec {SCRIPTS / 'phaseb.py'} replay "$(cd "$(dirname "$0")" && pwd)" "$@"
""")
    (b / "replay.sh").chmod(0o755)
    (b / "README.md").write_text(f"# Run {rid} ({kind}): {'PASS' if passed else 'FAIL'}\n\nRequest {r.req}, feature "
                                 f"`{r.feature}`. Inputs in `manifest.yaml`, tests in `tests.yaml`, results in `results/`.\n"
                                 f"Replay: `./replay.sh` (or `--dry-run`).\n")


def route_failure(r, level, bundle, log, loop):
    max_loops = LIM.get("integration_loops", 2) + r.st["loops"].get(f"{level}-extra", 0)
    d = r.decision(f"{level}-red")
    if d == "Retry one more loop":
        # v0.23.22: the answer was never read: the same question came back for ever
        r.st["loops"][f"{level}-extra"] = r.st["loops"].get(f"{level}-extra", 0) + 1
        max_loops += 1
        r.log(f"{level}: PO gave one more fix loop ({loop + 1} of {max_loops})")
    if d == "Open a CHANGE request":
        raise Human(f"{level}-red", f"{level} is red and waits for your CHANGE request (`/nivi <change>`); after it, "
                    f"Retry. Bundle: {bundle}", ["Retry", "Stop here"])
    if loop >= max_loops:
        raise Human(f"{level}-red", f"{level} still red after {loop} fix loops. Bundle: {bundle}",
                    ["Retry one more loop", "Stop here"])
    q = (f"{level} run failed. Bundle: {bundle} (manifest.yaml, tests.yaml, results/). Packages: "
         f"{r.ws / '10-teams/packages.yaml'}. Log tail:\n{log[-3000:]}\nReturn the analysis as your answer and "
         "put cause / package / swr in the NIVI-RESULT JSON.")
    causes = ("package", "test", "environment", "requirement", "integration")    # P-006: integration = cross-ECU -> SIA
    res = {}
    for n, m in enumerate(("haiku", "sonnet", "opus"), 1):     # v0.10: a routing decision, Haiku first
        res = r.llm("test-analyst", m, "failure-routing", q, cwd=r.ws, add_dirs=[r.root, r.dir], read_only=True,
                    attempt=n)
        if res.get("cause") in causes and (res.get("cause") != "package" or res.get("package") in r.st["packages"]):
            break
    (bundle / "failure-analysis.md").write_text(res.get("text", ""))
    cause, key = res.get("cause"), res.get("package")
    if cause == "integration":
        # P-006 Entry 2: a failure whose evidence spans more than one ECU goes to the SIA (it reaches every side),
        # not to a team builder that can see only its own box
        r.log(f"{level} failure is cross-ECU (test analyst) -> System Integration Architect")
        sres = sia_session(r, "diagnose", f"Failing bundle: {bundle} (failure-analysis.md by the test analyst). "
                           f"Reproduce with `sia.py accept|probe|exp`, find the hop / experiment that fails and the owner; "
                           f"write {bundle / 'failure-analysis-sia.md'} and put cause (package | requirement | environment) "
                           "and package (<ecu>/<team>) in the NIVI-RESULT.", writes=[bundle])
        cause, key = sres.get("cause") or "integration", sres.get("package")
        r.log(f"{level} SIA diagnosis: cause {cause}, package {key}: {str(sres.get('summary'))[:200]}")
        if (bundle / "failure-analysis-sia.md").exists():
            (bundle / "failure-analysis.md").write_text((bundle / "failure-analysis.md").read_text() + "\n\n## SIA\n\n"
                                                        + (bundle / "failure-analysis-sia.md").read_text())
    if cause == "package" and key in r.st["packages"]:
        ps = r.st["packages"][key]
        reset_package(ps, **{"phase": "build", "tier": "opus",
                   "feedback": f"{level} failure routed to this package: {bundle / 'failure-analysis.md'}"})
        r.log(f"{level} failure routed back to {key}: {bundle / 'failure-analysis.md'}")
        r.st["loops"][level if level != "integration" else "integration"] = loop + 1
        for s in ("B5-crews", "B11-integration", "B13-system"):
            r.st["steps"][s] = "pending"
        r.save()
        raise Rewind()
    if cause == "test" and level == "integration" and key in r.st["packages"]:
        # v0.27.1 (audit #10): a wrong team test goes to that package's test writer (CHANGE re-entry, tests phase,
        # as route_ecu_bench does), not to a PO Retry on unchanged input
        reset_package(r.st["packages"][key], **{"phase": "tests", "cr_reopen": True, "cr": "INTEGRATION-TEST",
                                                "cr_feedback": str(bundle / "failure-analysis.md"),
                                                "feedback": f"{level} failure: your tests are wrong (test analyst); fix "
                                                            f"them, keep every test ID: {bundle / 'failure-analysis.md'}"})
        r.log(f"{level} failure (cause test) routed to the test writer of {key}: {bundle / 'failure-analysis.md'}")
        r.st["loops"][level] = loop + 1
        for s in ("B5-crews", "B11-integration", "B13-system"):
            r.st["steps"][s] = "pending"
        r.save()
        raise Rewind()
    if cause == "test" and level == "system" and loop < max_loops:
        r.st["system_ready"] = False
        r.st["system_feedback"] = f"the system-test bench is wrong; fix it: {bundle / 'failure-analysis.md'}"
        r.st["loops"]["system"] = loop + 1
        r.save()
        raise Rewind()
    raise Human(f"{level}-red", f"{level} failure, cause `{cause}` (not a single package): "
                f"{bundle / 'failure-analysis.md'}", ["Retry", "Open a CHANGE request", "Stop here"])


class Rewind(Exception):
    """A failure was routed back to a team package; restart from the crews."""


# ── system verification (SYS.4 / SYS.5) on an isolated internal network, plus the demo bundle

def studio_launcher_pids():
    """PIDs of running Studio launchers: argv[1] is the `xverse-studio` entry point and the arguments carry
    --autoverse-root (exact argv, not a text search: a shell whose command line mentions it never matches)."""
    pids = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            argv = (d / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if len(argv) > 2 and argv[1].endswith(b"/bin/xverse-studio") and b"--autoverse-root" in argv:
            pids.append(int(d.name))
    return pids


STUDIO_RUN_NOW = "Run the Studio tests now (I am not using the desktop)"
STUDIO_SKIP = "Skip the Studio tests (recorded as not run)"


def studio_busy():
    """v0.22: why Studio cannot be used now ('' when free): a running launcher, or its API / router ports taken."""
    import socket
    if studio_launcher_pids():
        return "a Studio launcher is running"
    for port in (8881, 7447, 7448):
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", port)) == 0:
                return f"port {port} is in use"
    return ""


BENCH_NOT_ENROLLED = "bench: no enrolled Autoverse installation"


def bench_enrolled(r):
    """L-22: True when the try-out's Studio data folder holds an enrolled Autoverse installation record."""
    root = getattr(r, "root", None)
    return root is None or (Path(root) / "studio-data" / "autoverse-installation.private.json").exists()


def studio_gate(r, rows):
    """v0.22: Studio runs take over the desktop (windows, injected keys). With `studio_runs: ask` the PO confirms each
    B13 visit; a busy Studio always stops here. The gate runs before any bench work, so a stop repeats nothing."""
    if not rows:
        return
    d = r.decision("B13-studio")
    if d == STUDIO_SKIP:
        r.st["studio_skipped"] = True
        r.st.pop("studio_skip_reason", None)
        return
    if not bench_enrolled(r):
        # L-22 (REQ-002 2026-11-13/14): the bench Studio data folder has no enrolled Autoverse installation, so
        # Autoverse-card tests always block at preflight. Record them "not run (bench)" and send them to B14 (the
        # PO's enrolled Studio) instead of asking the PO twice.
        r.st["studio_skipped"] = True
        r.st["studio_skip_reason"] = BENCH_NOT_ENROLLED
        r.log(f"B13 Studio tests: {len(rows)} not run ({BENCH_NOT_ENROLLED}) -> B14 live run (L-22)")
        return
    r.st.pop("studio_skipped", None)
    r.st.pop("studio_skip_reason", None)
    opts = [STUDIO_RUN_NOW, STUDIO_SKIP, "Stop here"]
    busy = studio_busy()
    if busy:
        raise Human("B13-studio", f"{len(rows)} system test(s) need X-Verse Studio, but {busy}. Stop that Studio first "
                    "(nothing is changed in it), then choose.", opts)
    if settings_of(r.req)["studio_runs"] == "ask" and d != STUDIO_RUN_NOW:
        raise Human("B13-studio", f"{len(rows)} system test(s) run in X-Verse Studio: the factory starts Studio from the "
                    "try-out clones, drives the manual window with injected keys and stops it. Do not use the desktop "
                    "meanwhile.", opts)


def platform_env(r):
    """v0.24.4 (REQ-002 L-18): the X-Verse tree a Studio run uses = `<try-out root>/platform` (the workspace's tree with
    the changed repos from the try-out clones; never the user's own tree). Empty when it does not exist."""
    p = Path(r.root) / "platform"
    env = {"PLATFORM_TREE": str(p)} if p.is_dir() else {}
    # v0.25.5 (REQ-002 B13 15:28: studio_run defaulted to the USER's workspace data dir and launcher log): a Studio
    # run of a try-out always uses the try-out's own data folder and log, never the workspace's private/studio-data
    d = Path(r.root) / "studio-data"
    d.mkdir(mode=0o700, exist_ok=True)
    env.update({"NIVI_STUDIO_DATA_DIR": str(d.resolve()), "NIVI_STUDIO_LOG": str((Path(r.root) / "studio.log").resolve())})
    return env


# v0.27.1 (audit #22): studio_run.py has no distinct environment exit code; these markers in a row's log mean the
# bench could not run the test (preflight not ready, stale receipts, enrollment scratch, one-use token, a busy desktop)
# Audit review #4: only markers from BEFORE the feature's own preflight call (studio_run.py launcher / sign-in, the
# bench preflight of studio_preflight.py, a busy desktop). "RuntimeError: preflight <status>" (studio_run.py _run:
# the feature's blueprint preflight was not ready) is the feature's verdict: FAIL, never "not run".
STUDIO_ENV = re.compile(r"HUMAN_ACTION|MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE|"
                        r"FAIL receipts|one-use sign-in token|launcher did not publish bootstrap\.json|"
                        r"Studio is already running|port \d+ is in use|a Studio launcher is running")
STUDIO_FEATURE_PREFLIGHT = re.compile(r"RuntimeError: preflight (?!ready)\w+")


def studio_env_reason(log):
    """'' or the environment marker of a failed Studio row (recorded as not run (bench), not FAIL)."""
    try:
        txt = Path(log).read_text(errors="replace")
    except OSError:
        return ""
    pf = STUDIO_FEATURE_PREFLIGHT.search(txt)
    m = STUDIO_ENV.search(txt, 0, pf.start() if pf else len(txt))    # a marker after the feature preflight: FAIL
    return f"bench: {m.group(0).strip()}" if m else ""


def run_studio_rows(r, sd, b, rows):
    """v0.22: run the `studio: true` rows (each a script calling studio_run.py) with the try-out root and the tool."""
    out_rows = []
    for t in rows:
        if r.st.get("studio_skipped"):
            out_rows.append({"test": t["test"], "sys": t.get("sys", []), "pass": False,
                             "not_run": r.st.get("studio_skip_reason") or "skipped by the PO"})
            continue
        out = b / "captures" / t["test"]
        out.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "OUT": str(out), "TRYOUT_ROOT": str(r.root), "STUDIO_RUN": str(SCRIPTS / "studio_run.py"),
               **platform_env(r)}
        ok = run_script(["bash", str(sd / t["script"])], sd, env, t.get("timeout_s", 1800), b / "results" / f"{t['test']}.log")
        env_why = "" if ok else studio_env_reason(b / "results" / f"{t['test']}.log")
        if env_why:
            out_rows.append({"test": t["test"], "sys": t.get("sys", []), "pass": False, "studio": True, "not_run": env_why})
            r.log(f"B13 {t['test']} (Studio): NOT RUN ({env_why}): environment, not a test verdict")
            continue
        out_rows.append({"test": t["test"], "sys": t.get("sys", []), "pass": ok, "studio": True})
        r.log(f"B13 {t['test']} (Studio): {'PASS' if ok else 'FAIL'}")
    return out_rows


def check_compose(f):
    errs = []
    try:
        y = yaml.safe_load(Path(f).read_text())
    except Exception as e:  # noqa: BLE001
        return [f"compose.yaml unreadable: {e}"]
    for n, s in (y.get("services") or {}).items():
        img = str(s.get("image", ""))
        if not (img.startswith("xverse-tryout/") or img in ALLOWED_PUBLIC_IMAGES):
            errs.append(f"service {n}: image {img} is not a try-out image")
        if "build" in s:
            errs.append(f"service {n}: no build in compose (images come from the integrator)")
        for k in ("ports", "network_mode", "privileged", "pid", "ipc", "devices", "cap_add"):
            if k in s:
                errs.append(f"service {n}: `{k}` is not allowed")
        for v in s.get("volumes", []) or []:
            src = str(v).split(":")[0] if isinstance(v, str) else str(v.get("source", ""))
            if src.startswith("/") or src.startswith("~") or ".." in src:
                errs.append(f"service {n}: volume {v} outside the system-tests folder")
    for n, net in (y.get("networks") or {"default": {}}).items():
        if not (net or {}).get("internal"):
            errs.append(f"network {n} must be `internal: true`")
    return errs


# P-005 §3 (REQ-002 2026-11-14: six live runs, each found one more real-environment defect): before the system tests
# and before any live run is offered, the real QNX ECU and the card's bridge run once without Studio (hpc_smoke.py).
SMOKE_SKIP = "Skip the smoke (recorded as not run)"


SMOKE_TIMEOUT_S = 1500       # > hpc_smoke.py's own total deadline (TOTAL_S 1200 s) + its bounded cleanup (190 s)
SMOKE_CONTAINERS = ("hpc-qnx-runner", "hpc-someip-bridge")     # hpc_smoke.py RUNNER / BRIDGE (exact names)


def enrolment_record():
    return Path(nivi_paths._vnext_ws()) / "private" / "studio-data" / "hpc-enrolment.json"


def smoke_applies(r):
    """The feature's ECUs include `hpc`, or the workspace's hpc enrolment exists and the plan names the hpc card."""
    pk = r.ws / "10-teams" / "packages.yaml"
    if "hpc" in {p.get("ecu") for p in (packages(r) or {}).get("packages") or []}:
        return True
    rec = enrolment_record()
    return rec.is_file() and pk.is_file() and bool(re.search(r"\bhpc\b", pk.read_text()))


def _read_json(f):
    try:
        return json.loads(Path(f).read_text()) if Path(f).is_file() else {}
    except (OSError, ValueError):
        return {}


def enrolled_mismatch(rc_f, rec_f):
    """'' or why the enrolled hpc image is not the deployed release candidate's: the RC's QNX image digest when the
    factory recorded one in deployed-rc.json (`qnx_digest`), else the enrolment record must be newer than
    deployed-rc.json (the RC is deployed first, then its image is released and enrolled)."""
    if not Path(rec_f).is_file():
        return "no hpc enrolment record"
    rec, rc = _read_json(rec_f), _read_json(rc_f)
    want, have = rc.get("qnx_digest"), rec.get("qnx_digest")
    if want:
        return "" if want == have else f"the enrolled QNX image {str(have)[:19]}… is not the release candidate's " \
                                       f"{str(want)[:19]}…"
    if Path(rc_f).exists() and Path(rec_f).stat().st_mtime < Path(rc_f).stat().st_mtime:
        return "the hpc enrolment record is older than the deployed release candidate (deployed-rc.json)"
    return ""


def smoke_cleanup(r, out):
    """After a killed hpc_smoke.py (its own cleanup never ran): remove both smoke containers by exact name and stop the
    smoke's private zenohd when it recorded its pid (and that pid is still a zenohd). Returns what was done."""
    did = []
    for n in SMOKE_CONTAINERS:
        p = sh(["docker", "rm", "-f", n], timeout=120)
        did.append(f"docker rm -f {n}: rc {p.returncode}")
    pf = Path(out) / "zenohd.pid"
    try:
        pid = int(pf.read_text().strip())
        if b"zenohd" in (Path("/proc") / str(pid) / "cmdline").read_bytes().split(b"\0")[0]:
            os.kill(pid, signal.SIGTERM)
            did.append(f"private zenohd {pid} stopped")
    except (OSError, ValueError):
        pass
    r.log("B14 real-environment smoke cleanup after a timeout: " + "; ".join(did))
    return did


def b13_smoke(r, d=""):
    """[] or the `SMOKE-hpc` bench row. `d` = the PO's B13-smoke answer (read ONCE by the caller). FAIL raises
    B13-smoke (Retry / Skip = not run / Stop); NOT RUN and a timeout come back as a `not_run` row; never beside
    Studio."""
    if not smoke_applies(r):
        return []
    d = d or ""
    row = {"test": "SMOKE-hpc", "sys": [], "smoke": True}
    if d.startswith("Skip"):
        r.log("B13 real-environment smoke: NOT RUN (skipped by the PO)")
        return [{**row, "pass": False, "not_run": "skipped by the PO"}]
    busy = studio_busy()
    if busy:
        r.log(f"B13 real-environment smoke: NOT RUN ({busy})")
        return [{**row, "pass": False, "not_run": f"bench: {busy}"}]
    out = r.ws / "30-system-verification" / "smoke" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    p = sh([sys.executable, str(SCRIPTS / "hpc_smoke.py"), "--out", str(out), "--json"], timeout=SMOKE_TIMEOUT_S)
    if p.returncode == 124 and "TIMEOUT: NIVI sh()" in (p.stderr or ""):
        smoke_cleanup(r, out)
        r.log(f"B13 real-environment smoke: NOT RUN (timed out after {SMOKE_TIMEOUT_S} s)")
        return [{**row, "pass": False, "not_run": f"hpc_smoke.py timed out after {SMOKE_TIMEOUT_S} s (containers "
                 f"removed, private zenohd stopped); logs: {out}", "timeout": True}]
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError) as e:
        res = {"verdict": "FAIL", "rows": [["FAIL", "hpc_smoke.py", (str(e) + " " + (p.stderr or "")[-300:])[:300]]]}
    if res["verdict"] == "NOT RUN":
        r.log(f"B13 real-environment smoke: NOT RUN ({res.get('reason')})")
        return [{**row, "pass": False, "not_run": f"bench: {res.get('reason')}"}]
    ok = res["verdict"] == "PASS"
    r.log(f"B13 real-environment smoke: {'PASS' if ok else 'FAIL'} ({out})")
    if not ok:
        bad = "; ".join(f"{x[1]}: {x[2]}" for x in res.get("rows", []) if x[0] == "FAIL")
        raise Human("B13-smoke", f"The real-environment smoke of the hpc card (real QNX ECU + the card's bridge, no "
                    f"Studio) FAILED: {bad[:800]}. Logs: {out}", ["Retry", SMOKE_SKIP, "Stop here"])
    return [{**row, "pass": True, "evidence": str(out)}]


def runtime_smoke(r):
    """P-005: the real-environment smoke runs in B14 right after the release candidate is deployed and enrolled (in B13
    the deployed card and image are still the old ones), once per deployed release candidate AND enrolled image (key =
    deployed-rc.json mtime + the enrolment record's qnx_digest). Each PO answer is read once. Only an explicit PO Skip
    is recorded as not run: a busy bench, a refusal (exit 3), a timeout or an enrolled image that is not the release
    candidate's raise B14-smoke; a FAIL raises B13-smoke."""
    f = r.ws / "30-system-verification" / "deployed-rc.json"
    rec_f = enrolment_record()
    key = f"{f.stat().st_mtime:.0f}" if f.exists() else "none"
    key += ":" + str(_read_json(rec_f).get("qnx_digest") or "none")
    done = r.st.get("runtime_smoke") or {}
    if done.get("rc") == key and (done.get("pass") or done.get("not_run")):
        return
    d14, d13 = r.decision("B14-smoke") or "", r.decision("B13-smoke") or ""
    opts = ["Retry", SMOKE_SKIP, "Stop here"]
    if d14.startswith("Skip") or d13.startswith("Skip"):
        with LOCK:
            r.st["runtime_smoke"] = {"rc": key, "pass": False, "not_run": "skipped by the PO", "evidence": None}
        r.log("B14 real-environment smoke: NOT RUN (skipped by the PO)")
        return r.save()
    if not smoke_applies(r):
        with LOCK:
            r.st["runtime_smoke"] = {"rc": key, "pass": False, "not_run": "no hpc card", "evidence": None}
        return r.save()
    why = enrolled_mismatch(f, rec_f)
    if why:
        raise Human("B14-smoke", f"The real-environment smoke must test the release candidate's QNX image, but {why}: "
                    "enrol the release candidate's image first (hpc_release.py release + enrol), then Retry.", opts)
    busy = studio_busy()
    if busy:
        raise Human("B14-smoke", f"The real-environment smoke of the deployed release candidate needs Studio stopped "
                    f"({busy}). Stop Studio (after stopping any run), then Retry.", opts)
    rows = b13_smoke(r, d13)
    nr = rows[0].get("not_run") if rows else None
    if nr:
        raise Human("B14-smoke", f"The real-environment smoke of the deployed release candidate was NOT RUN ({nr}). "
                    "Clear the cause, then Retry (or Skip: recorded as not run).", opts)
    with LOCK:
        r.st["runtime_smoke"] = {"rc": key, "pass": bool(rows and rows[0].get("pass")), "not_run": None,
                                 "evidence": rows[0].get("evidence") if rows else None}
    r.save()


BAD_SCRIPT = re.compile(r"autoverse|docker\s+(push|tag|rmi|build)|git\s+push|--network[ =]host|\bsudo\b|rm\s+-rf\s+/(?!tmp)")


def step_system(r):
    loop = r.st["loops"].setdefault("system", 0)
    if (r.decision("B13-setup") or "").startswith("Skip"):
        r.st["runs"].setdefault("system", []).append({"run": "not-run", "pass": False, "not_run": "PO decision"})
        r.save()
        return DONE
    sd = r.ws / "30-system-verification" / "system-tests"
    imgs = sorted({f"xverse-tryout/{r.feature}/{yaml.safe_load(harness_of(r, p).read_text())['image']}:integrated"
                   for p in in_stage(r)})
    _restore_integrated(r, imgs)
    for rnd in range(1, LIM.get("attempts_per_tier", 3) + 1):
        if (sd / "tests.yaml").exists() and r.st.get("system_ready"):     # v0.19.8: compose.yaml is optional
            break
        fb = r.st.get("system_feedback")
        uc_lines = r.uc_file.read_text().splitlines()
        s13 = next((i for i, l in enumerate(uc_lines) if re.match(r"^## 13\.", l)), None)
        s14 = next((i for i, l in enumerate(uc_lines) if re.match(r"^## 14\.", l)), len(uc_lines))
        bf = write_brief(r, "system-validator", [
            ("UC §13 verification plan", "\n".join(uc_lines[s13:s14])[:20000] if s13 is not None else "(no §13)"),
            ("UC index", uc_index(r)),
            ("Contract", f"```yaml\n{contract_ids(r)[1]}\n```"),
            ("Integrated images", "\n".join(f"- {i}" for i in imgs)),
            ("Bench templates (verified; copy and adapt, do not rediscover)", "\n".join(
                f"- `{t}`: " + ", ".join(x.name for x in sorted(t.rglob('*')) if x.is_file()) + (
                    f"\n\n{(t / 'RUNBOOK.md').read_text()}" if (t / "RUNBOOK.md").exists() else "")
                for t in sorted((HOME / "templates" / "system").glob("*")))),
            ("Test tools and tests in the clones", "\n".join(
                f"- {p['repo']}: " + ", ".join([f for f in git(clone_of(r, p), "ls-files", check=False).splitlines()
                                                if "/tools/" in f or "/tests/" in f][:30]) for p in in_stage(r))),
            ("Previous system handoff", (r.ws / "30-system-verification" / "handoff.md").read_text()[-4000:]
             if (r.ws / "30-system-verification" / "handoff.md").exists() else "")])
        res = r.llm_c("system-validator", "sonnet" if rnd == 1 else "opus", "test-writing",
                    f"Feature `{r.feature}`. Start with your brief: {bf}. UC (do not read whole): {r.uc_file}. Contract: {r.ws / '10-teams/interface-contract.yaml'}. "
                    f"Integrated try-out images: {imgs}. Clones (read-only): {r.root}. Write into "
                    f"{r.ws / '30-system-verification' / 'system-tests'} only: start from the bench template in the brief. "
                    f"Do NOT write demo-src now. v0.19.8: the system tests run on the EXISTING X-Verse vECUs after the "
                    f"release candidate is deployed at B14: judge each §13 row by `scenario:` (CARLA live run), "
                    f"`live: true` + a read-only script (SYS.4 interfaces), or a test case B11 already runs; no own "
                    f"compose project unless the PO asked for one (then project name xvt-{r.feature})."
                    + (f"\nRework: {fb}" if fb else "") + HANDOFF_RULE.format(f=r.ws / "30-system-verification" / "handoff.md"), cwd=r.ws,
                    writes=[r.ws / "30-system-verification"], add_dirs=[r.root, nivi_paths.XVERSE_KB], attempt=rnd)
        errs = check_compose(sd / "compose.yaml") if (sd / "compose.yaml").exists() else []
        for t_ in ((yaml.safe_load((sd / "tests.yaml").read_text()) or []) if (sd / "tests.yaml").exists() else []):
            if isinstance(t_, dict) and t_.get("live") and t_.get("script") and (sd / t_["script"]).is_file() \
                    and LIVE_BENCH_INVASIVE.search((sd / t_["script"]).read_text()):
                errs.append(f"{t_['script']}: a live system test must be read-only (no run/stop/restart/kill)")
        if not (sd / "tests.yaml").exists():
            errs.append("tests.yaml missing")
        for s in sd.glob("*.sh"):
            if BAD_SCRIPT.search(s.read_text()):
                errs.append(f"{s.name} uses a forbidden command (autoverse / push / tag / host network / sudo)")
        if res["status"] == "done" and not errs:
            r.st["system_ready"] = True
            break
        r.st["system_feedback"] = "; ".join(errs) or res.get("summary")
        r.save()
    else:
        raise Human("B13-setup", f"The system validator could not produce a valid system test setup: "
                    f"{r.st.get('system_feedback')}", ["Retry", "Skip system tests (recorded as not run)", "Stop here"])
    tests = yaml.safe_load((sd / "tests.yaml").read_text()) or []
    studio_rows = [t for t in tests if t.get("studio")]              # v0.22: judged by a real X-Verse Studio run
    studio_gate(r, studio_rows)
    tests = [t for t in tests if not t.get("studio")]
    runnable = [t for t in tests if not (t.get("needs_runtime") or t.get("live") or t.get("scenario"))]
    reused = b11_reuse(r, sd, runnable)        # v0.19.7 rule 3c: a system test that B11 already ran is not run again
    runnable = [t for t in runnable if t["test"] not in reused]
    rid = run_id(sh(["git", "-C", str(r.ws.parent), "rev-parse", "HEAD"]).stdout.strip() or "0000000")
    b = r.ws / "30-system-verification" / "runs" / rid
    while b.exists():           # v0.23.22: a second B13 run in the same minute crashed on mkdir
        b = b.with_name(b.name + "b")
    rid = b.name
    (b / "results").mkdir(parents=True)
    (b / "captures").mkdir()
    proj = f"xvt-{r.feature}"
    dc = ["docker", "compose", "-p", proj, "-f", str(sd / "compose.yaml")]
    results = run_studio_rows(r, sd, b, studio_rows)
    for t in tests:
        if t["test"] in reused:
            ok, ev = reused[t["test"]]
            (b / "results" / f"{t['test']}.log").write_text(f"REUSED from B11 (same commit): {ev}\n")
            results.append({"test": t["test"], "sys": t.get("sys", []), "pass": ok, "reused": ev})
            r.log(f"B13 {t['test']}: {'PASS' if ok else 'FAIL'} (reused B11 evidence {ev})")
    if not runnable:
        r.log(f"B13: all {len(reused)} runnable system tests reused from B11; no bench container started")
    # v0.25.6 (REQ-002 B13: SYS-T-05 is a static analysis; "compose.yaml is optional" (v0.19.8) but B13 still ran
    # `compose up` on the missing file and reported bring-up FAIL): no compose.yaml = rows run without a bench
    bench = runnable and (sd / "compose.yaml").exists()
    if runnable and not bench:
        r.log(f"B13: no system-tests/compose.yaml: {len(runnable)} runnable row(s) run without a bench container")
    purge_project(proj) if bench else None
    up = sh(dc + ["up", "-d"], cwd=sd, timeout=600) if bench else subprocess.CompletedProcess([], 0, "", "")
    try:
        if up.returncode:
            results.append({"test": "bring-up", "pass": False, "log": up.stderr[-1500:]})
        else:
            for t in runnable:
                out = b / "captures" / t["test"]
                out.mkdir(parents=True, exist_ok=True)
                env = {**os.environ, "OUT": str(out), "COMPOSE": " ".join(dc) if bench else "", "PROJECT": proj,
                       "TRYOUT_ROOT": str(r.root)}
                ok = run_script(["bash", str(sd / t["script"])], sd, env, t.get("timeout_s", 600),
                                b / "results" / f"{t['test']}.log")
                results.append({"test": t["test"], "sys": t.get("sys", []), "pass": ok})
                r.log(f"B13 {t['test']}: {'PASS' if ok else 'FAIL'}")
            if live_bench_mode():   # v0.17 (PR-003): the teams' ECU bench tests run on the live X-Verse at B14
                r.log("B13 ECU bench tests -> B14 on the live X-Verse (virtual bench, v0.17)")
            elif bench:
                ecu_bench_tests(r, b, dc, proj)
            if bench:
                (b / "results" / "compose.log").write_text(sh(dc + ["logs", "--no-color"], cwd=sd).stdout[-200000:])
    finally:
        if bench:
            sh(dc + ["down", "-v", "--remove-orphans"], cwd=sd, timeout=300)
            purge_project(proj)
    (b / "results" / "summary.yaml").write_text(yaml.safe_dump(results, sort_keys=False))
    shutil.copytree(sd, b / "system-tests")
    # v0.23.22: a test the PO skipped (Studio) is "not run", not a failure: it is not routed to a team (the test
    # analyst blamed a package for it); H2 still lists it (h2_blockers: not run)
    not_run = [x["test"] for x in results if x.get("not_run")]
    passed = all(x["pass"] or x.get("not_run") for x in results)
    write_bundle(r, b, rid, "system", [{"compose": str(sd / "compose.yaml"), "images": imgs}], in_stage(r), passed)
    r.st["runs"].setdefault("system", []).append({"run": rid, "pass": passed, "not_run": not_run, "not_run_runtime":
                                                  [t["test"] for t in tests if t.get("needs_runtime")]})
    if passed:
        make_demo_bundle(r, rid, b)
    r.save()
    if not passed:
        route_failure(r, "system", b, yaml.safe_dump(results), loop)
    return DONE


def integration_sha(r, e):
    """The merged commit of an integration entry: recorded since v0.27.1, else the run's manifest.yaml."""
    if e.get("sha"):
        return e["sha"]
    mf = r.ws / "20-ecu-integration" / "runs" / str(e.get("run")) / "manifest.yaml"
    try:
        m = yaml.safe_load(mf.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None
    return next((x.get("sha") for x in m.get("repos") or [] if x.get("repo") == e.get("repo")), None)


def b11_reuse(r, sd, runnable):
    """v0.19.7 (rule 3c, PO 2026-11-10): a B13 system test whose script runs a test case that the latest PASSING B11
    integration run already executed (same JUnit test name) takes that verdict as evidence instead of running again.
    v0.27.1 (audit #8): only the LATEST integration entry of each repo counts, and only when its commit is the current
    nivi/<feature> HEAD (older integrations of other commits are never evidence).
    Returns {test id: (pass, evidence path)} for the covered tests only."""
    cases = {}
    latest = {}
    for e in r.st.get("runs", {}).get("integration", []):
        latest[e.get("repo")] = e
    heads = rc_shas(r)
    for e in latest.values():
        if not e.get("pass"):
            continue
        sha, head = integration_sha(r, e), heads.get(e.get("repo"))
        if not sha or not head or sha != head:
            continue
        j = r.ws / "20-ecu-integration" / "runs" / e["run"] / "results" / "junit.xml"
        if not j.exists():
            continue
        try:
            root = ET.parse(j).getroot()
        except ET.ParseError:
            continue
        for tc in root.iter("testcase"):
            n = tc.get("name", "")
            if n and n not in cases:
                cases[n] = (not tc.findall("failure") and not tc.findall("error"), str(j))
    out = {}
    for t in runnable:
        f = sd / str(t.get("script") or "")
        if not f.is_file():
            continue
        txt = f.read_text()
        hits = [n for n in cases if len(n) > 8 and re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", txt)]
        if hits:
            out[t["test"]] = (all(cases[n][0] for n in hits), ", ".join(sorted({cases[n][1] for n in hits})) +
                              f" [{', '.join(hits)}]")
    return out


def ecu_bench_tests(r, b, dc, proj):
    """v0.8 (§21.9): the teams' ECU bench tests (tests.yaml entries under */container/*) run here, while the isolated
    bench is up, with the same OUT / COMPOSE / PROJECT contract as the system tests. Script only. Results go to
    results/container.xml (JUnit) for the trace and the board; a failure is a visible trace gap at H2, never an LLM
    routing loop (no tokens)."""
    cases = []
    for p in in_stage(r):
        tf = team_dir(r, p) / "tests.yaml"
        tests = [t for t in (yaml.safe_load(tf.read_text()) or [] if tf.exists() else []) if isinstance(t, dict)]
        c = clone_of(r, p)
        for f in sorted({str(t.get("file", "")) for t in tests if "/container/" in str(t.get("file", ""))}):
            path = c / f
            if not path.exists() or path.suffix not in (".sh", ".py"):
                continue
            if BAD_SCRIPT.search(path.read_text(errors="replace")):
                cases.append((path.stem, "FAIL", f, "refused: forbidden command"))
                continue
            out = b / "captures" / "ecu-bench" / path.stem
            out.mkdir(parents=True, exist_ok=True)
            log = b / "results" / "ecu-bench" / f"{path.stem}.log"
            env = {**os.environ, "OUT": str(out), "COMPOSE": " ".join(dc), "PROJECT": proj}
            ok = run_script(["bash" if path.suffix == ".sh" else "python3", str(path)], path.parent, env, 300, log)
            txt = log.read_text(errors="replace") if log.exists() else ""
            found = re.findall(r"^\s*([A-Za-z][\w-]*): (PASS|FAIL)\b(.*)$", txt, re.M)
            for name, v, why in found or [(path.stem, "PASS" if ok else "FAIL", "")]:
                cases.append((name, v, f, why.strip() or txt[-300:]))
    if not cases:
        return
    def x(s):
        return str(s).replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    body = "".join(f'<testcase name="{x(n)}" classname="ecu-bench" file="{x(f)}">'
                   + (f'<failure message="{x(w)[:300]}"/>' if v == "FAIL" else "") + "</testcase>" for n, v, f, w in cases)
    nf = sum(1 for c_ in cases if c_[1] == "FAIL")
    (b / "results" / "container.xml").write_text(f'<?xml version="1.0"?><testsuite name="ecu-bench" tests="{len(cases)}" '
                                                 f'failures="{nf}">{body}</testsuite>\n')
    r.log(f"B13 ECU bench tests: {len(cases) - nf}/{len(cases)} PASS (results/container.xml; failures are trace gaps)")


def purge_project(proj):
    """Remove every container and network of a try-out compose project, including profile-only services."""
    if not proj.startswith("xvt-"):
        raise RuntimeError(f"refusing to purge non-try-out project {proj}")
    lab = f"label=com.docker.compose.project={proj}"
    ids = sh(["docker", "ps", "-aq", "--filter", lab]).stdout.split()
    if ids:
        sh(["docker", "rm", "-f", *ids])
    nets = sh(["docker", "network", "ls", "-q", "--filter", lab]).stdout.split()
    if nets:
        sh(["docker", "network", "rm", *nets])


LIVE_BENCH_INVASIVE = re.compile(r"\$COMPOSE\s+(run|stop|restart|kill|start|pause)\b|adas_exec\s+kill\b|\bkill\s+-9\b")
LIVE_BENCH_BUILD = re.compile(r"make\.sh|\bbazel\s+build\b")
LIVE_BENCH_THROWAWAY = re.compile(r"\$COMPOSE\s+run\b")


def pi_reachable():
    """Constitution v1.3: no runtime work on the X-Verse while the external board is on the network (as liverun.py)."""
    sys.path.insert(0, str(SCRIPTS))
    import liverun
    return liverun.pi_reachable()


def live_bench_mode():
    """v0.17 (PR-003): the live X-Verse is the virtual ECU bench when config.yaml liverun.bench_services maps services."""
    return bool((CFG.get("liverun") or {}).get("bench_services"))


def twin_up(r):
    """v0.19: is the factory's isolated twin of this feature running (xvtwin.py)?"""
    return bool(sh(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project=xvb-{r.feature}"]).stdout.strip())


def ecu_bench_live(r, dest, lifecycle=False, only=None, twin=False):
    """v0.17 (PR-003, PO 2026-11-10: the X-Verse simulation is the factory's virtual bench, shift left): run the teams'
    ECU bench tests (tests.yaml entries under */container/*) against the PO's running X-Verse stack. scripts/xv-compose
    stands in for `docker compose` and maps the contract's service names to the stack's containers
    (config.yaml liverun.bench_services). Read-only tests always run; tests that kill, stop or restart the PO's
    containers run only with lifecycle=True (the PO's OK); a test that needs a throw-away container or a build is
    NOT RUN with its reason. Writes <dest>/results/container.xml (JUnit; trace via results.collect)."""
    import json as _json
    if pi_reachable():
        raise RuntimeError("the Pi (172.31.42.22) is reachable: no runtime work on the X-Verse (constitution v1.3)")
    mp = dict((CFG.get("liverun") or {}).get("bench_services") or {})
    running = set(sh(["docker", "ps", "--format", "{{.Names}}"]).stdout.split())
    if twin:      # v0.19: the isolated twin: a real compose project, lifecycle + throw-away containers allowed
        tw = _json.loads(sh([sys.executable, str(SCRIPTS / "xvtwin.py"), "env", r.req]).stdout or "{}")
        if not tw or not twin_up(r):
            raise RuntimeError(f"no twin running for {r.feature}: xvtwin.py up {r.req}")
        mp = {s_: f"xvb-{r.feature}-{s_}" for s_ in mp if f"xvb-{r.feature}-{s_}" in running}
        lifecycle = True
    dest = Path(dest)
    (dest / "results" / "ecu-bench").mkdir(parents=True, exist_ok=True)
    env0 = {**os.environ, "COMPOSE": str(SCRIPTS / "xv-compose"), "XV_BENCH_MAP": _json.dumps(mp),
            "XV_BENCH_LOG": str(dest / "results" / "ecu-bench" / "xv-compose.log"), "PROJECT": "xverse-live",
            "XV_ALLOW_LIFECYCLE": "1" if lifecycle else "0", "XVBENCH": str(SCRIPTS / "xvbench.py"),
            "SNIFF": str(SCRIPTS / "someip_sniff.py"), **(tw if twin else {})}
    cases = []    # (name, verdict PASS|FAIL|SKIP, file, why)
    if lifecycle and not twin and sh(["pgrep", "-f", "run_autoverse.py"]).returncode == 0:
        # 2026-11-10 incident: run_autoverse.py stops the whole X-Verse when a supervised container is not Running
        raise RuntimeError("lifecycle tests are blocked while run_autoverse.py supervises the stack: a restart or stop "
                           "of an ECU container makes it shut down all of X-Verse (CONTAINER_CHECK_INTERVAL 5 s)")
    fresh = []
    if lifecycle and not twin:   # the PO's OK: start the ECUs under test fresh, so start-up tests see a small, complete log window
        ecus = sorted({p.get("ecu", "") for p in in_stage(r)})
        fresh = [x for e in ecus for x in ((CFG.get("liverun") or {}).get("ecu_runtime", {}).get(e, {})
                                           .get("containers") or []) if x in mp.values() and x in running
                 and x not in ("bridge-e2e", "autoverse-zenoh-router")]
        for x in fresh:
            r.log(f"B14 ECU bench: fresh start of {x} (PO's OK, --lifecycle)")
            sh(["docker", "restart", x], timeout=180)
        time.sleep(20)
    for p in in_stage(r):
        tf = team_dir(r, p) / "tests.yaml"
        tests = [t for t in (yaml.safe_load(tf.read_text()) or [] if tf.exists() else []) if isinstance(t, dict)]
        byfile = {}
        for t in tests:
            if "/container/" in str(t.get("file", "")):
                byfile.setdefault(str(t["file"]), []).append(t)
        c = clone_of(r, p)
        for f, ts in sorted(byfile.items()):
            if only and Path(f).stem not in only:
                continue
            path = c / f
            names = [t.get("name") or t.get("test") for t in ts]
            if not path.exists() or path.suffix not in (".sh", ".py"):
                continue
            txt = path.read_text(errors="replace")
            why = ("refused: forbidden command" if BAD_SCRIPT.search(txt) else
                   "build check: the PO's build (make.sh), not the live bench" if LIVE_BENCH_BUILD.search(txt) else
                   "needs a throw-away container from the image (compose run): not on the live stack"
                   if LIVE_BENCH_THROWAWAY.search(txt) and not twin else
                   "kills / stops the PO's ECU: lifecycle test (ecu-bench --lifecycle, PO's OK, no run_autoverse supervisor)"
                   if LIVE_BENCH_INVASIVE.search(txt) and not lifecycle else "")
            if why:
                cases += [(n, "FAIL" if why.startswith("refused") else "SKIP", f, why) for n in names]
                continue
            ecu = p.get("ecu", "")
            stack = [x for x in ((CFG.get("liverun") or {}).get("ecu_runtime", {}).get(ecu, {}).get("containers") or [])]
            if twin:   # the ECU's live containers -> their twin containers (same compose service names)
                live_mp = dict((CFG.get("liverun") or {}).get("bench_services") or {})
                stack = [mp[s_] for s_, ctr_ in live_mp.items() if ctr_ in stack and s_ in mp]
                if not stack:
                    cases += [(n, "SKIP", f, f"ECU {ecu} is not in the twin (xvtwin.py up {r.req} --with <service>)")
                              for n in names]
                    continue
            if stack and not all(x in running for x in stack):
                cases += [(n, "SKIP", f, f"ECU {ecu} not running on the X-Verse ({', '.join(stack)})") for n in names]
                continue
            out = dest / "captures" / "ecu-bench" / path.stem
            out.mkdir(parents=True, exist_ok=True)
            log = dest / "results" / "ecu-bench" / f"{path.stem}.log"
            tlog = out / "xv-compose.notes"
            tlog.unlink(missing_ok=True)
            since = sh(["docker", "inspect", "-f", "{{.State.StartedAt}}", stack[0]]).stdout.strip() if stack else ""
            ok = run_script(["bash" if path.suffix == ".sh" else "python3", str(path)], path.parent,
                            {**env0, "OUT": str(out), "XV_TEST_LOG": str(tlog), "XV_SINCE": since}, 300, log)
            out_txt = log.read_text(errors="replace") if log.exists() else ""
            notes = tlog.read_text() if tlog.exists() else ""
            if "NOT-ON-BENCH" in notes or "TRUNCATED" in notes:
                why = ("needs " + ", ".join(sorted(set(re.findall(r"NOT-ON-BENCH (\S+)", notes)))) +
                       ": not a service of the X-Verse stack (team probe missing)" if "NOT-ON-BENCH" in notes else
                       "start-up evidence older than the log window: needs a fresh ECU start (ecu-bench --lifecycle)")
                cases += [(n, "SKIP", f, why) for n in names]
                continue
            found = re.findall(r"^\s*([A-Za-z][\w-]*): (PASS|FAIL)\b(.*)$", out_txt, re.M)
            for name, v, w in found or [(names[0], "PASS" if ok else "FAIL", "")]:
                cases.append((name, v, f, w.strip() or out_txt[-300:]))
    prev = dest / "results" / "container.xml"
    if only and prev.exists():   # a subset re-run keeps the earlier verdicts of the other tests
        done = {c_[0] for c_ in cases}
        for t in ET.parse(prev).getroot().iter("testcase"):
            if t.get("name") in done:
                continue
            fl = t.find("failure")
            sk = t.find("skipped")
            cases.append((t.get("name"), "FAIL" if fl is not None else "SKIP" if sk is not None else "PASS",
                          t.get("file"), (fl if fl is not None else sk).get("message", "") if (fl is not None or sk is not None) else ""))
    if lifecycle and fresh:   # ITC-154 leaves the AEB stopped and ITC-155 stops the container: give the PO their stack back
        for x_ in fresh:
            r.log(f"B14 ECU bench: restoring {x_} after the lifecycle tests")
            sh(["docker", "restart", x_], timeout=180)
    if not cases:
        return None
    def x(v):
        return str(v).replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    body = "".join(f'<testcase name="{x(n)}" classname="ecu-bench-{"twin" if twin else "live"}" file="{x(f)}">'
                   + (f'<failure message="{x(w)[:300]}"/>' if v == "FAIL" else
                      f'<skipped message="{x(w)[:300]}"/>' if v == "SKIP" else "") + "</testcase>"
                   for n, v, f, w in cases)
    nf = sum(1 for c_ in cases if c_[1] == "FAIL")
    ns = sum(1 for c_ in cases if c_[1] == "SKIP")
    (dest / "results" / "container.xml").write_text(
        f'<?xml version="1.0"?><testsuite name="ecu-bench-live" tests="{len(cases)}" failures="{nf}" skipped="{ns}">'
        f'{body}</testsuite>\n')
    where = f"the isolated twin xvb-{r.feature}" if twin else "the live X-Verse"
    summ = (f"ECU bench on {where}: {len(cases) - nf - ns} PASS, {nf} FAIL, {ns} NOT RUN of {len(cases)} "
            f"({dest / 'results' / 'container.xml'})")
    md = ["", f"## ECU bench tests on {where} ({'v0.19 twin' if twin else 'v0.17, PR-003'})", "",
          "| test | verdict | file | reason / evidence |", "|---|---|---|---|"]
    md += [f"| {n} | {'NOT RUN' if v == 'SKIP' else v} | `{f}` | {str(w).splitlines()[-1][:160] if str(w).strip() else ''} |"
           for n, v, f, w in cases]
    rep = dest / "report.md"
    if rep.exists():
        rep.write_text(rep.read_text() + "\n".join(md) + "\n")
    else:
        (dest / "ecu-bench.md").write_text("\n".join(md) + "\n")
    r.log("B14 " + summ)
    return {"pass": len(cases) - nf - ns, "fail": nf, "not_run": ns, "file": str(dest / "results" / "container.xml"),
            "dir": str(dest), "cases": [list(c_) for c_ in cases]}


def run_script(cmd, cwd, env, timeout, logfile):
    """Run an agent-written test script with output to a file (background children cannot hold a pipe open)."""
    logfile.parent.mkdir(parents=True, exist_ok=True)
    with open(logfile, "w") as f:
        try:
            p = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                               timeout=timeout, start_new_session=True)
            return p.returncode == 0
        except subprocess.TimeoutExpired:
            f.write(f"\nNIVI: timeout after {timeout} s\n")
            return False


def make_demo_bundle(r, rid, sysrun):
    src = r.ws / "30-system-verification" / "demo-src"
    d = r.ws / "30-system-verification" / "demo" / rid
    if src.exists():
        shutil.copytree(src, d, dirs_exist_ok=True)
    (d / "recording").mkdir(parents=True, exist_ok=True)
    caps = sysrun / "captures"
    if caps.exists():
        shutil.copytree(caps, d / "captures", dirs_exist_ok=True)
        timeline = sorted(caps.rglob("*.csv"))
        if timeline:
            shutil.copy(timeline[0], d / "recording" / "signal-timeline-isolated.csv")
    shutil.copy(sysrun / "manifest.yaml", d / "manifest.yaml")
    (d / "README.md").write_text(f"# Demo bundle {rid}\n\n- What you should see: `expected.md`\n- Recorded signal "
                                 "timeline (isolated system run): `recording/`\n- Live run in CARLA (needs the deployed stack "
                                 f"stopped): `/nivi demo {r.feature}` or `./demo.sh --attended`\n")
    r.st["demo"] = str(d)


def deployed_running(r):
    snap = r.root / ".factory" / "golden-snapshot.txt"
    names = {ln.split()[1] for ln in snap.read_text().splitlines() if ln.startswith("container ")} if snap.exists() else set()
    running = set(sh(["docker", "ps", "--format", "{{.Names}}"]).stdout.split())
    return sorted(n for n in running if n in names or not n.startswith("xvt-"))


def _demo_writer(r, src, rows, sd):
    return r.llm_c("system-validator", "opus", "test-writing",
                    f"DEMO mode for feature `{r.feature}`: write only {src} (expected.md, scenarios/, demo.sh) for the "
                    f"runtime rows {[t['test'] for t in rows]} of {sd}. System tests already pass: read "
                    f"{r.ws / '30-system-verification' / 'handoff.md'} first. UC §13: "
                    f"`{SCRIPTS / 'uc_tools.py'} index {r.uc_file}` then Read with offset. Guide: "
                    f"~/xverse-factory/knowledge/guides/07-howto-carla-signal-to-ecu.md. Clones (read-only): {r.root}.",
                    cwd=r.ws, writes=[src], add_dirs=[r.root, nivi_paths.XVERSE_KB],
                    bash=[f"Bash({SCRIPTS / 'uc_tools.py'}:*)"])


def _restore_integrated(r, imgs):
    """v0.16: B11 re-tags :integrated only for repos it re-integrates; the H2 disk release drops the tags of the others.
    Restore a missing :integrated tag from the newest PASSING integration bundle of that image (same tested image)."""
    have = set(sh(["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"]).stdout.split())
    runs = sorted((r.ws / "20-ecu-integration" / "runs").glob("*/manifest.yaml"), reverse=True)
    for want in imgs:
        if want in have:
            continue
        repo_img = want.rsplit(":", 1)[0]
        for mf in runs:
            m = yaml.safe_load(mf.read_text()) or {}
            if m.get("verdict") != "pass":
                continue
            src = next((x.get("image") for x in m.get("repos", m.get("items", [])) or []
                        if str(x.get("image", "")).startswith(repo_img + ":")), None)
            if src is None:
                txt = mf.read_text()
                hit = re.search(re.escape(repo_img) + r":([0-9a-f]{7,40})", txt)
                src = f"{repo_img}:{hit.group(1)}" if hit else None
            if src and src in have:
                sh(["docker", "tag", src, want])
                r.log(f"B13 restored {want} from {src} (passing integration {mf.parent.name})")
                break
        else:
            r.log(f"B13 WARN no passing integration image found for {want}")


LIVE_O = "Plan the live run (sim agent, Sonnet) and run it with the PO on the X-Verse"
LIVE_DONE = "Live run done: take its automatic verdicts"
LIVE_RETRY = "Drive again automatically (after I fixed the cause)"


def _liverun(r, *args, timeout=120):
    return sh([str(SCRIPTS / "liverun.py"), *args, r.req], timeout=timeout)


PLAN_AGAIN = "Plan again (the factory or the UC was fixed)"   # v0.25.12 (REQ-002 B14: no way to rerun the sim agent)


def _sim_plan(r):
    """v0.15 B14 'S2 simulation': init (script) + the sim agent only when the plan is missing or for an older UC
    version (cached in live-run.yaml) + validate (script)."""
    cfg = r.ws / "30-system-verification" / "live-run.yaml"
    if r.st["decisions"].get("B14-live") == PLAN_AGAIN:     # v0.25.12: the PO asked for a new plan; not a live-gate answer
        r.st["decisions"].pop("B14-live")
        r.save()
    if not cfg.exists():
        _liverun(r, "init")
    v = _liverun(r, "validate")
    if v.returncode == 0:
        return v.stdout
    res = r.llm_c("sim-agent", "sonnet", "test-writing",
                  f"You are the NIVI Factory simulation agent: read {Path.home() / '.claude/agents/nivi-sim-agent.md'} "
                  f"and follow it. Task: plan {r.req}. Workspace: {r.ws} (UC {r.uc_file.name}). Clones (read-only, for "
                  f"the cluster app log tag only): {r.root}. Only file you may write: {cfg}. "
                  # v0.25.11 (REQ-002 B14: the agent ran ~/xverse-factory/scripts/liverun.py from its definition, the
                  # permission named the release copy: every validate was refused and the plan was never checked)
                  f"Check the plan with exactly `{SCRIPTS / 'liverun.py'} validate {r.req}` until it says VALIDATE PASS; "
                  f"UC index: `{SCRIPTS / 'uc_tools.py'} index {r.uc_file}`. Scenarios are the UC §13 scenarios "
                  f"(their names), each with expect checks.",
                  cwd=r.ws, writes=[cfg], add_dirs=[r.root, HOME / "skills"],
                  bash=[f"Bash({d / t}:*)" for d in (SCRIPTS, HOME / "scripts") for t in ("liverun.py", "uc_tools.py")]
                       + [f"Bash(python3 {d / t}:*)" for d in (SCRIPTS, HOME / "scripts") for t in ("liverun.py", "uc_tools.py")])
    v = _liverun(r, "validate")
    if v.returncode:
        raise Human("B14-live", f"The sim agent's live-run plan does not validate ({res.get('summary')}).",
                    [PLAN_AGAIN, "Skip runtime tests (recorded as not run)", "Stop here"], v.stdout[-1500:])
    return v.stdout


def _live_verdicts(r):
    runs = sorted((r.ws / "30-system-verification" / "live").glob("2*/report.json"))
    if not runs:
        return None
    h = sh([sys.executable, str(SCRIPTS / "traces.py"), "harvest", r.req])      # v0.19: grow the trace library
    if h.stdout.strip():
        r.log(f"B14 traces: {h.stdout.strip().splitlines()[-1][:160]}")
    # v0.16d: live/MERGE_FROM names the first valid run of the current deployment (the conductor writes it, e.g. after
    # a bench-invalid run or a re-drive with --only). Per scenario the newest verdict other than NOT RUN of the runs
    # from there on counts; without the file only the newest run counts (as before).
    mf = r.ws / "30-system-verification" / "live" / "MERGE_FROM"
    first = mf.read_text().strip() if mf.exists() else ""
    use = [x for x in runs if first and x.parent.name >= first] or runs[-1:]
    sc, src = {}, {}
    for x in use:
        for k, v in (json.loads(x.read_text()).get("scenarios", {}) or {}).items():
            if v != "NOT RUN" or k not in sc:
                sc[k], src[k] = v, x.parent.name
    ok = bool(sc) and all(v == "PASS" for v in sc.values())
    return {"status": "pass" if ok else "fail", "mode": "live", "report": str(use[-1].parent / "report.md"),
            "scenarios": sc, "sources": src, "runs": sorted({x.parent.name for x in use})}


TEAM_NOT_RUN = ("team probe missing", "throw-away container")   # NOT RUN reasons the team must fix (not the bench)


def known_gaps(ws):
    """v0.19.16 (PO 2026-11-10, PR-006): tests the PO accepted as known gaps (30-system-verification/known-gaps.yaml).
    They are never routed back to a team; the H2 evidence lists them with the PO's decision."""
    f = Path(ws) / "30-system-verification" / "known-gaps.yaml"
    return {g["test"]: g for g in (yaml.safe_load(f.read_text()) or [] if f.exists() else []) if g.get("test")}


def route_ecu_bench(r, eb):
    """v0.17 (constitution v1.5 rule 3b): a FAIL of a team's ECU test on the live X-Verse, or a NOT RUN the team must
    fix (missing probe, needs a throw-away container), goes back to the owning package's test writer like a CHANGE
    re-entry (tests phase; red against the committed code -> builder). Routing is by test file -> package (scripts,
    no LLM). After `ecu_bench_loops` loops (config limits, default 2) the PO decides at the node `ecu-bench-red`."""
    if not eb or not eb.get("cases"):
        return
    owner = {}
    for p in in_stage(r):
        tf = team_dir(r, p) / "tests.yaml"
        for t in (yaml.safe_load(tf.read_text()) or [] if tf.exists() else []):
            if isinstance(t, dict) and t.get("file"):
                owner.setdefault(str(t["file"]), p["key"])
    bad, kg = {}, known_gaps(r.ws)
    for name, v, f, why in eb["cases"]:
        if name in kg:
            r.log(f"B14 ECU bench {name}: {v}, accepted known gap ({kg[name].get('pr', '')}, PO {kg[name].get('by', '')}): "
                  "not routed")
            continue
        if v == "FAIL" or (v == "SKIP" and any(x in str(why) for x in TEAM_NOT_RUN)):
            if f in owner:
                bad.setdefault(owner[f], []).append((name, "FAIL" if v == "FAIL" else "NOT RUN", f, why))
    if not bad:
        return
    loop = r.st["loops"].get("ecu-bench", 0)
    d = r.decision("ecu-bench-red")
    if d and d.startswith("Accept"):
        return
    if loop >= LIM.get("ecu_bench_loops", 2) and not (d and d.startswith("Retry")):
        lst = "; ".join(f"{k.split('/')[0]}/{key_team(k)}: " + ", ".join(x[0] for x in v) for k, v in bad.items())
        raise Human("ecu-bench-red", f"ECU tests on the live X-Verse still red after {loop} loop(s): {lst}. "
                    f"Results: {eb['file']}", ["Accept as known gaps", "Retry one more loop", "Stop here"])
    for k, items in bad.items():
        fb = Path(eb["dir"]) / "results" / f"ecu-bench-feedback-{k.replace('/', '_')}.md"
        rows = "\n".join(f"| {n} | {v} | `{f}` | {str(w).strip().splitlines()[-1][:200] if str(w).strip() else ''} |"
                         for n, v, f, w in items)
        fb.write_text(
            f"# ECU tests of `{k}` on the live X-Verse (B14, loop {loop + 1})\n\n"
            f"Run folder `{eb['dir']}` (logs per test in `results/ecu-bench/<file stem>.log`).\n\n"
            "| test | verdict | file | reason / evidence |\n|---|---|---|---|\n" + rows + "\n\n"
            "## What to do\n"
            f"- Read the skill `{ECU_BENCH_SKILL}` and the real samples (`{XVBENCH} samples <ECU>`) first.\n"
            "- Decide per test: wrong test (guessed log text, wrong side, case, missing probe) -> fix the test against the "
            "real evidence (prefer the sniffer); right test, wrong behaviour -> keep the test, the builder fixes the code.\n"
            "- A NOT RUN for a missing probe or a throw-away container is yours: build the probe inside the ECU, or move "
            "the check to a static / harness test. Keep every test ID.\n"
            f"- Check each changed test with `{XVBENCH} try <file> --clone <clone>` before you commit.\n")
        ps = r.st["packages"][k]
        reset_package(ps, **{"phase": "tests", "cr_reopen": True, "cr": "ECU-BENCH", "cr_feedback": str(fb),
                   "feedback": f"your ECU tests on the live X-Verse are red or not runnable: {fb}"})
        r.log(f"B14 ECU bench -> {k}: {len(items)} test(s) back to the test writer ({fb})")
    r.st["loops"]["ecu-bench"] = loop + 1
    r.st["decisions"].pop("ecu-bench-red", None)
    r.st["decisions"]["B14-runtime"] = LIVE_O     # the next pass re-runs the live run without asking again (v1.5 3b)
    for s_ in STEPS[STEPS.index("B5-crews"):]:
        r.st["steps"][s_] = "pending"
    r.save()
    raise Rewind()


def bench_from_file(eb):
    """v0.27.1 (audit #6): the ECU bench result saved in runtime.ecu_bench (no cases) with its cases read back from
    its results/container.xml, so an ecu-bench-red answer is routed after a restart without re-running the bench."""
    f = Path(str((eb or {}).get("file") or ""))
    if not f.is_file():
        return None
    try:
        root = ET.parse(f).getroot()
    except ET.ParseError:
        return None
    cases = []
    for t in root.iter("testcase"):
        fl, sk = t.find("failure"), t.find("skipped")
        cases.append([t.get("name"), "FAIL" if fl is not None else "SKIP" if sk is not None else "PASS", t.get("file"),
                      (fl if fl is not None else sk).get("message", "") if (fl is not None or sk is not None) else ""])
    return {**eb, "cases": cases}


def _live_ecu_bench(r):
    """v0.17: the read-only ECU bench tests on the live X-Verse, into the newest live run (once per run)."""
    if not live_bench_mode():
        return None
    runs = sorted((r.ws / "30-system-verification" / "live").glob("2*/report.json"))
    if not runs or (runs[-1].parent / "results" / "container.xml").exists():
        return None
    try:
        eb = ecu_bench_live(r, runs[-1].parent, lifecycle=False)
    except RuntimeError as e:
        r.log(f"B14 ECU bench on the live X-Verse not run: {e}")
        return None
    # v0.19: lifecycle and throw-away-container tests that the live stack must not run go to the isolated twin
    skip = sorted({Path(c_[2]).stem for c_ in (eb or {}).get("cases", []) if c_[1] == "SKIP"
                   and re.search(r"lifecycle test|throw-away container", str(c_[3]))})
    # v0.19.5 PO rule (existing-first): the twin is used only if it was started because the existing vECUs cannot run them
    if eb and skip and twin_up(r):
        r.log(f"B14 ECU bench: {len(skip)} lifecycle / throw-away test file(s) -> the isolated twin xvb-{r.feature}")
        try:
            eb = ecu_bench_live(r, runs[-1].parent, only=skip, twin=True) or eb
        except RuntimeError as e:
            r.log(f"B14 ECU bench on the twin not run: {e}")
    elif eb and skip:
        r.log(f"B14 ECU bench: {len(skip)} lifecycle / throw-away test file(s) NOT RUN on the existing vECUs (they need "
              "a restart of the PO's stack: `phaseb.py ecu-bench REQ --lifecycle` with the PO's OK); a copy of an existing "
              "ECU only if the existing vECUs cannot run them AND the PO accepts it (xvtwin.py up --reason --po-approved)")
    return eb


def system_rows_live(r, got):
    """v0.19.8 (PO 2026-11-10, one system level on the existing vECUs): after the release candidate is deployed and
    driven, the §13 rows of tests.yaml are judged on the live X-Verse: rows with `live: true` and a script run it with
    the live bench environment (xv-compose -> the stack's containers, read-only; SNIFF, XVBENCH); rows with
    `scenario: <§13 id>` take that scenario's live verdict. Returns {test: PASS|FAIL|NOT RUN}."""
    import json as _json
    sd = r.ws / "30-system-verification" / "system-tests"
    f = sd / "tests.yaml"
    rows = [t for t in (yaml.safe_load(f.read_text()) or [] if f.exists() else []) if isinstance(t, dict)]
    sc = (got or {}).get("scenarios") or {}
    out = {}
    import criteria
    for t in rows:
        if t.get("scenario"):
            vs = [v for k, v in sc.items() if criteria.scenario_of(k, [str(t["scenario"])])]
            out[t["test"]] = ("PASS" if vs and all(str(v).upper() == "PASS" for v in vs) else
                              "FAIL" if vs else "NOT RUN")
    live = [t for t in rows if t.get("live") and t.get("script")]
    acc = (r.ws / "03-system-architecture" / "sia" / "acceptance.yaml").exists()     # P-006: the SIA's acceptance test
    if (live or acc) and not pi_reachable():
        # v0.28.4 (REQ-002 SYS-T-01 "runner not found": the rows ran after SYS-T-10 stopped the PVM): the rows judge
        # the ECUs, so they run only while the card's ECUs are healthy; else NOT RUN (bench), never FAIL
        hc = sh([sys.executable, str(SCRIPTS / "liverun.py"), "health", r.req], timeout=300)
        if hc.returncode:
            for t in live:
                out[t["test"]] = "NOT RUN (bench: the ECUs are not up)"
            r.log(f"B14 live system rows NOT RUN: ECU health failed ({(hc.stdout + hc.stderr).strip()[-200:]})")
            return out
        dest = r.ws / "30-system-verification" / "live" / f"system-{now()[:19].replace(':', '')}"
        dest.mkdir(parents=True, exist_ok=True)
        mp = dict((CFG.get("liverun") or {}).get("bench_services") or {})
        env = {**os.environ, "COMPOSE": str(SCRIPTS / "xv-compose"), "XV_BENCH_MAP": _json.dumps(mp),
               "XV_BENCH_LOG": str(dest / "xv-compose.log"), "PROJECT": "xverse-live", "XV_ALLOW_LIFECYCLE": "0",
               "XVBENCH": str(SCRIPTS / "xvbench.py"), "SNIFF": str(SCRIPTS / "someip_sniff.py")}
        for t in live:
            txt = (sd / t["script"]).read_text() if (sd / t["script"]).is_file() else ""
            if LIVE_BENCH_INVASIVE.search(txt) or BAD_SCRIPT.search(txt):
                out[t["test"]] = "NOT RUN"
                r.log(f"B14 system {t['test']}: NOT RUN (stops/restarts the PO's stack or uses a forbidden command)")
                continue
            o = dest / t["test"]
            o.mkdir(exist_ok=True)
            ok = run_script(["bash", str(sd / t["script"])], sd, {**env, "OUT": str(o)}, t.get("timeout_s", 300),
                            dest / f"{t['test']}.log")
            out[t["test"]] = "PASS" if ok else "FAIL"
            r.log(f"B14 system {t['test']} (live, SYS.4): {out[t['test']]}")
        if acc:
            # P-006: the integration acceptance test of the SIA spike, re-run on the deployed release candidate
            # (read-only probes per pair of ECUs); a FAIL is a B14-system finding like any live row
            ok = run_script([sys.executable, str(SCRIPTS / "sia.py"), "accept", r.req, "--where", "live"], r.ws, dict(os.environ),
                            600, dest / "SIA-ACCEPT.log")
            out["SIA-ACCEPT"] = "PASS" if ok else "FAIL"
            r.log(f"B14 system SIA-ACCEPT (SIA integration acceptance, live): {out['SIA-ACCEPT']}")
    return out


RCD_O = "Deploy the release candidate (factory: undo the older deliveries, apply, build, restart)"
RCD_NOW = "Drive what is deployed now (the evidence is not of the release candidate)"
RCD_HAND = "I deployed them by hand: continue"
RCD_RESTARTED = "I restarted the stack: continue"


def rc_of_run(r, got=None):
    """v0.19.8: the release candidate the live run was made on, or nothing. v0.27.1 (audit #7): read from the live run
    folders themselves (`rc.json`, written by liverun.py arm/drive from deployed-rc.json), not from today's
    deployed-rc.json: an old run is never stamped with the current release candidate. Every run the verdicts come
    from must carry the same release candidate."""
    if r.st.get("live_on_old_deploy"):
        return {}
    lv = r.ws / "30-system-verification" / "live"
    names = (got or {}).get("runs") or ([Path(got["report"]).parent.name] if (got or {}).get("report") else [])
    rcs = []
    for n in names:
        try:
            d = json.loads((lv / n / "rc.json").read_text())
        except (OSError, ValueError):
            d = run_after_deploy(r, n)      # a run armed before v0.27.1: only if made after the current deployment
        if not d.get("release_candidate"):
            return {}
        rcs.append(d["release_candidate"])
    if not rcs or any(x != rcs[0] for x in rcs):
        return {}
    return {"release_candidate": rcs[0]}


def run_after_deploy(r, name):
    """A live run without rc.json (armed before v0.27.1) carries the deployed release candidate only when the run
    folder (YYYYMMDD-HHMMSS-...) was made after the deployment recorded in deployed-rc.json; else nothing."""
    f = r.ws / "30-system-verification" / "deployed-rc.json"
    try:
        d = json.loads(f.read_text())
        at = dt.datetime.fromisoformat(d["at"])
        made = dt.datetime.strptime(name[:15], "%Y%m%d-%H%M%S").astimezone()
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return {"release_candidate": d.get("release_candidate")} if d.get("ok") and made >= at else {}


def rc_stale(r, rc):
    """v0.27.1 (audit #7): why a live run's release candidate is not the current one ('' = current)."""
    if not rc:
        return "the live run carries no release candidate record (rc.json): it was not made on a deployed RC"
    cur = rc_shas(r)
    stale = [k for k, v in rc.items() if k in cur and not (cur[k] or "").startswith(str(v))]
    return f"the live run was made on an older release candidate ({', '.join(stale)} changed since)" if stale else ""


def new_deploy(r):
    """v0.27.1 (audit #7): a new deployment starts a new evidence series: live/MERGE_FROM (the first valid run of the
    previous deployment) no longer applies."""
    mf = r.ws / "30-system-verification" / "live" / "MERGE_FROM"
    if mf.exists():
        mf.unlink()
        r.log("B14 deploy: live/MERGE_FROM removed (it named a run of the previous deployment)")


def owned_bazel_targets(clone, hy, pk):
    """v0.19.10 (REQ-001 B14: aeb_probe never compiled before the deploy): every directory a package owns in a Bazel
    repo that holds a BUILD file is built at B11 (`//<dir>/...`), so nothing the deployment uses is first compiled on
    the PO's X-Verse."""
    src = ((hy.get("check") or {}).get("src") or "").strip("/")
    if "bazel" not in str((hy.get("check") or {}).get("build", "")) + str((hy.get("test") or {}).get("cmd", "")):
        return []
    out = []
    for p in pk:
        for o in p.get("owned_paths") or []:
            d = Path(clone) / o
            if not o.endswith("/") or not d.is_dir() or not ((d / "BUILD").exists() or (d / "BUILD.bazel").exists()):
                continue
            rel = o.strip("/")
            if src:
                if not rel.startswith(src + "/"):
                    continue
                rel = rel[len(src) + 1:]
            t = f"//{rel}/..."
            if t not in out:
                out.append(t)
    return out


def rc_deploy(r):
    """v0.19.8 (PO 2026-11-10): before the drive, the X-Verse workspace (v0.26) must run the release candidate (rcdeploy.py).
    Deploying onto the PO's X-Verse is always the PO's decision (never the autonomous policy)."""
    tool = [sys.executable, str(SCRIPTS / "rcdeploy.py")]
    d = r.decision("B14-deploy")
    if d == RCD_NOW:
        r.st["live_on_old_deploy"] = True
        r.save()
        return
    if d and d.startswith("Skip"):
        r.st["decisions"]["B14-live"] = "Skip runtime tests (recorded as not run)"
        r.save()
        return "again"
    pl = sh(tool + ["plan", r.req, "--json"], timeout=1800)
    try:
        plan_ = json.loads(pl.stdout[pl.stdout.index("{"):])
    except ValueError:
        raise Human("B14-deploy", f"The release candidate deploy plan failed: {(pl.stdout + pl.stderr)[-600:]}",
                    [RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])
    f = r.ws / "30-system-verification" / "deployed-rc.json"
    ok_file = f.exists() and json.loads(f.read_text()).get("ok")
    if plan_.get("deployed_rc") and ok_file:
        r.st.pop("live_on_old_deploy", None)
        return
    pend = json.loads(f.read_text()).get("restart_by_hand") if f.exists() else None
    if plan_.get("deployed_rc") and pend and d != RCD_RESTARTED:
        raise Human("B14-deploy", f"The release candidate is applied and built; restart these ECUs (or the stack) by "
                    f"hand, then continue: {', '.join(pend)}.",
                    [RCD_RESTARTED, RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])
    if plan_.get("deployed_rc") and d != RCD_RESTARTED:
        sh(tool + ["apply", r.req, "--by", "PO (already deployed)"], timeout=600)
        new_deploy(r)
        return
    text = sh(tool + ["plan", r.req, "--no-build"], timeout=600).stdout
    if d == RCD_RESTARTED:
        sh(tool + ["restarted", r.req, "--by", "PO (B14-deploy)"], timeout=60)
        new_deploy(r)
        r.st.pop("live_on_old_deploy", None)
        r.save()
        return
    if d == RCD_O or d == RCD_HAND:
        manual = plan_.get("no_recipe", [])     # ECUs without a recipe: the PO deploys them (asked after the apply)
        res = sh(tool + ["apply", r.req, "--by", "PO (B14-deploy)", *(["--manual", *manual] if manual else [])],
                 timeout=7200)
        r.log(f"B14 release candidate deploy: rc {res.returncode}: {(res.stdout + res.stderr)[-300:]}")
        new_deploy(r)
        if res.returncode == 0 and (d == RCD_HAND or not manual):
            r.st.pop("live_on_old_deploy", None)
            r.save()
            return
        r.st["decisions"].pop("B14-deploy", None)
        if res.returncode == 0:
            raise Human("B14-deploy", "The release candidate is applied and built for the ECUs the factory can deploy. "
                        f"These ECUs have no deploy recipe: {', '.join(manual)}. Deploy them by hand on the X-Verse "
                        f"(plan below), then continue.\n{text}",
                        [RCD_HAND, RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])
        if res.returncode == 3:              # applied + built; supervised stack: the PO restarts by hand
            raise Human("B14-deploy", "The release candidate is applied and built. run_autoverse.py supervises the "
                        "stack, so the factory does not restart ECU containers (a stop takes all of X-Verse down). "
                        + (f"Deploy {', '.join(manual)} by hand (no recipe), then r" if manual else "R") +
                        f"estart the stack (or these ECUs) yourself, then continue. {(res.stdout)[-400:]}",
                        [RCD_RESTARTED, RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])
        raise Human("B14-deploy", f"The release candidate deploy failed or was refused:\n{(res.stdout + res.stderr)[-1200:]}",
                    [RCD_O, RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])
    raise Human("B14-deploy", "The X-Verse does not run the release candidate, so a live run now would test older code. "
                "Deploy it first (undo + apply with undo, ECU builds with your own tooling, ECU restarts; no image is "
                f"rebuilt):\n{text}", [RCD_O, RCD_NOW, "Skip runtime tests (recorded as not run)", "Stop here"])


class heartbeat:
    """v0.19.15 (PO 2026-11-10: 'the factory seemed stuck'): a long scripted step writes a progress line to the
    events log every `every` seconds (what runs, for how long, the last line of its log), so the board and the
    conductor see it is alive."""

    def __init__(self, r, label, log=None, every=60):
        self.r, self.label, self.log, self.every = r, label, log, every
        self.stop = threading.Event()

    def _run(self):
        t0 = time.time()
        while not self.stop.wait(self.every):
            last = ""
            try:
                lf = self.log() if callable(self.log) else self.log
                if lf and Path(lf).exists():
                    tail = [x for x in Path(lf).read_text(errors="replace").splitlines() if x.strip()]
                    last = (": " + tail[-1].strip()[:160]) if tail else ""
            except OSError:
                pass
            self.r.log(f"PROGRESS {self.label}: running {int(time.time() - t0) // 60} min{last}")

    def __enter__(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def __exit__(self, *a):
        self.stop.set()


HEALTH_O = "I restarted the stack: check again and drive"


def replaced_containers(r):
    """L-24 (REQ-002 2026-11-14): containers a card of this feature replaces (`"replaces"` anywhere in a Studio
    blueprint contract of the try-out). B14-health expects them STOPPED, not healthy."""
    out = set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "replaces":
                    out.update([v] if isinstance(v, str) else [x for x in v if isinstance(x, str)])
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for f in Path(r.root).glob("*/services/studio-api/src/xverse_studio/blueprints/*-contract.json"):
        try:
            walk(json.loads(f.read_text()))
        except (OSError, ValueError):
            pass
    return sorted(out)


def ecu_health_gate(r, when, run=None):
    """v0.19.15 (PO 2026-11-10, PR-005): `liverun.py health` (processes alive, no crash in the ECU log). FAIL: the
    drive is not run, or its verdicts are void (no routing to the teams); the PO restarts the stack."""
    rep = replaced_containers(r)
    h = sh([sys.executable, str(SCRIPTS / "liverun.py"), "health", r.req] + (["--replaced", ",".join(rep)] if rep else []),
           timeout=300)
    if h.returncode == 0:
        r.log(f"B14 ECU health {when}: PASS")
        return
    bad = "; ".join(ln[5:] for ln in h.stdout.splitlines() if ln.startswith("FAIL"))[:900]
    r.log(f"B14 ECU health {when}: FAIL: {bad}")
    if when.startswith("after"):
        r.st["live"]["driven"] = False
        r.st["live"].setdefault("invalid_runs", []).append({"at": now(), "run": str(run or ""), "why": bad})
    r.st["decisions"].pop("B14-health", None)
    r.save()
    raise Human("B14-health", f"An ECU is not healthy {when}: {bad}. "
                + ("The drive's verdicts are void (BENCH INVALID): nothing goes back to the teams. " if
                   when.startswith("after") else "The drive was not started. ")
                + "run_autoverse.py supervises the stack, so the factory does not restart it: restart the stack, "
                  "then continue (the check runs again).",
                [HEALTH_O, "Skip runtime tests (recorded as not run)", "Stop here"])


SYSROWS_RERUN = "Re-run the live system rows (the bench state is restored)"
SYSROWS_ACCEPT = "Accept the failing rows as known gaps (recorded for H2)"


def system_rows_gate(r):
    """v0.28.4 (REQ-002 2026-11-15: SYS-T-01 / SYS-T-03 FAILED in B14's live system rows and B14 still said pass, so
    H2 would have shown a green release): a FAIL row of the live §13 system tests fails B14. The PO re-runs them
    (`phaseb.py sysrows REQ`, or this node's answer) or accepts them as known gaps (listed in the H2 evidence)."""
    rt = r.st.get("runtime") or {}
    fails = sorted(k for k, v in (rt.get("system_rows") or {}).items() if (v == "FAIL" or str(v).startswith(
                   "NOT RUN (bench")) and k not in (rt.get("accepted_fail") or []))
    if not fails:
        return
    rt["status"] = "fail"
    r.save()
    logs = sorted((r.ws / "30-system-verification" / "live").glob("system-*"))
    raise Human("B14-system", f"{len(fails)} live system test(s) FAILED or not run (bench) after the drive: "
                f"{', '.join(k + ' ' + str(rt['system_rows'][k]) for k in fails)}. "
                f"Logs: {logs[-1] if logs else '30-system-verification/live/system-*'}. Re-run them with the bench "
                "they need (e.g. the card up), or accept them as known gaps.",
                [SYSROWS_RERUN, SYSROWS_ACCEPT, "Stop here"])


def rerun_system_rows(r):
    """Re-judge the live system rows on what runs now (no LLM); returns the new rows."""
    rt = r.st.get("runtime") or {}
    rt["system_rows"] = system_rows_live(r, rt)
    fails = [k for k, v in rt["system_rows"].items() if v == "FAIL" or str(v).startswith("NOT RUN (bench")]
    rt["status"] = "fail" if fails else ("pass" if all(v == "PASS" for v in (rt.get("scenarios") or {}).values())
                                         else rt.get("status"))
    r.st["runtime"] = rt
    r.log(f"B14 live system rows re-run: {rt['system_rows']}")
    r.save()
    return rt["system_rows"]


def step_runtime(r):
    sd = r.ws / "30-system-verification" / "system-tests" / "tests.yaml"
    rows = [t for t in (yaml.safe_load(sd.read_text()) or []) if t.get("needs_runtime") or t.get("live")
            or t.get("scenario")] if sd.exists() else []
    if not rows:
        return DONE
    # v0.27.1 (audit #6): answers to nodes raised after B14-runtime was consumed are read first after a restart
    # (they were lost and B14-runtime was asked again; a live verdict could be overwritten by a new drive)
    if "ecu-bench-red" in r.st["decisions"] and (r.st.get("runtime") or {}).get("ecu_bench"):
        eb = bench_from_file((r.st["runtime"] or {})["ecu_bench"])
        if eb and eb.get("cases"):
            route_ecu_bench(r, eb)          # Accept -> returns; Retry -> back to the test writers (Rewind)
        else:
            r.log("B14 ecu-bench-red answer: the saved ECU bench results are gone; the recorded runtime verdict stands")
        r.st["decisions"].pop("ecu-bench-red", None)
        r.save()
        return DONE
    ds = r.st["decisions"].pop("B14-system", None)        # v0.28.4
    if ds and r.st.get("runtime"):
        if ds == SYSROWS_RERUN:
            rerun_system_rows(r)
        elif ds == SYSROWS_ACCEPT:
            rt = r.st["runtime"]
            rt["accepted_fail"] = sorted(k for k, v in (rt.get("system_rows") or {}).items()
                                         if v == "FAIL" or str(v).startswith("NOT RUN (bench"))
            rt["status"] = f"pass ({len(rt['accepted_fail'])} live system row(s) accepted as known gaps by the PO)"
            r.log(f"B14 live system rows accepted as known gaps: {rt['accepted_fail']}")
            r.save()
        system_rows_gate(r)
        return DONE
    if not r.st.get("live") and r.st["decisions"].get("B14-live"):
        d_ = r.st["decisions"]["B14-live"]
        if d_ == PLAN_AGAIN:                  # the sim agent's plan did not validate: plan again (= the live-run option)
            r.st["decisions"]["B14-runtime"] = LIVE_O
        elif d_.startswith("Skip"):
            r.st["decisions"].pop("B14-live")
            r.st["runtime"] = {"status": "not run (PO decision)", "rows": [t["test"] for t in rows]}
            r.save()
            return DONE
    dr = r.decision("B14-runtime-red")          # v0.23.22: this answer was never read (Skip re-ran the 40-min demo)
    if dr and dr.startswith("Skip"):
        r.st["runtime"] = {"status": "not run (PO decision after a red demo)", "rows": [t["test"] for t in rows]}
        r.save()
        return DONE
    if dr == "Retry":
        r.st["decisions"]["B14-runtime"] = "Retry the runtime demo"
    if r.st.get("live"):                                   # v0.15: plan made, the PO runs it (/nivi-live-run)
        dh = r.st["decisions"].pop("B14-health", None)      # v0.19.15: after a restart the gate simply runs again
        if dh and dh.startswith("Skip"):
            r.st["decisions"]["B14-live"] = dh
        d2 = r.decision("B14-live")
        if d2 == LIVE_RETRY:          # v0.23.22: an automatic drive that did not finish can be driven again
            r.st["live"]["driven"], d2 = False, None
            r.save()
        if d2 and d2.startswith("Skip"):
            r.st.pop("live")
            r.st["runtime"] = {"status": "not run (PO decision)", "rows": [t["test"] for t in rows]}
            r.save()
            return DONE
        if d2 == LIVE_DONE:
            got = _live_verdicts(r)
            why_old = rc_stale(r, rc_of_run(r, got).get("release_candidate")) \
                if got and not r.st.get("live_on_old_deploy") else ""
            if why_old:
                # v0.27.1 (audit #7): "done" counts only for a live run of the current release candidate
                r.log(f"B14 live run done refused: {why_old} ({', '.join(got.get('runs') or [])})")
                raise Human("B14-live", f"The newest live run is not evidence for this release candidate: {why_old}. "
                            f"Deploy the release candidate and run the live run again (`/nivi-live-run {r.req}`), then "
                            "choose 'done'.", [LIVE_DONE, LIVE_RETRY, "Skip runtime tests (recorded as not run)",
                                               "Stop here"])
            if got:
                eb = _live_ecu_bench(r)
                if eb:
                    got["ecu_bench"] = {k_: v_ for k_, v_ in eb.items() if k_ != "cases"}
                got["system_rows"] = system_rows_live(r, got)        # v0.19.8 SYS.4 on the live vECUs
                r.st.pop("live")
                r.st["runtime"] = {**got, "rows": [t["test"] for t in rows], **rc_of_run(r, got)}
                r.save()
                route_ecu_bench(r, eb)
                system_rows_gate(r)
                return DONE
        if not d2 and not r.st["live"].get("driven"):
            if rc_deploy(r) == "again":                    # v0.19.8: the drive tests the release candidate (PO decision)
                return step_runtime(r)
        if not d2 and not r.st["live"].get("driven"):
            runtime_smoke(r)        # P-005: the deployed release candidate's real ECU + bridge, before any live run
        if not d2 and not r.st["live"].get("driven"):
            ecu_health_gate(r, "before the drive")      # v0.19.15: never drive with a dead ECU process (PR-005)
        if not d2 and not r.st["live"].get("driven"):     # v0.16: the factory drives the run itself (no PO at the wheel)
            r.log("B14 S2 simulation: liverun.py drive (auto-driver, scripts, no LLM)")
            lv = r.ws / "30-system-verification" / "live"
            newest = lambda: max(lv.glob("*/drive.log"), key=lambda f: f.stat().st_mtime, default=None)
            with heartbeat(r, "B14 drive (CARLA scenarios)", newest):
                res = _liverun(r, "drive", timeout=60 * 30)
            if res.returncode == 124:          # v0.27.1 (audit #12): a hung drive leaves its recorders armed
                st_ = _liverun(r, "stop", timeout=120)
                r.log(f"B14 drive timed out after 30 min: liverun.py stop -> rc {st_.returncode}")
            r.st["live"]["driven"] = True
            r.st["live"]["drive_rc"] = res.returncode
            r.save()
            got = _live_verdicts(r) if res.returncode == 0 else None
            if got:
                r.log(f"B14 auto-drive verdicts: {got['scenarios']}")
                ecu_health_gate(r, "after the drive", run=got.get("report"))   # a crash during the run voids it
                with heartbeat(r, "B14 ECU bench (container tests on the live vECUs)"):
                    eb = _live_ecu_bench(r)
                if eb:
                    got["ecu_bench"] = {k_: v_ for k_, v_ in eb.items() if k_ != "cases"}
                got["system_rows"] = system_rows_live(r, got)        # v0.19.8 SYS.4 on the live vECUs
                r.st.pop("live")
                r.st["runtime"] = {**got, "rows": [t["test"] for t in rows], "driver": "factory (liverun.py drive)",
                                   **rc_of_run(r, got)}
                r.save()
                route_ecu_bench(r, eb)
                system_rows_gate(r)
                return DONE
            r.log(f"B14 auto-drive did not finish (rc {res.returncode}): {(res.stdout + res.stderr)[-300:]}")
            m = re.search(r"auto-drive not supported: [^\n→]*", res.stdout + res.stderr)
            if m:          # P-005 review: a native-pygame Studio card: straight to the attended live run, with why
                r.st["live"]["no_auto"] = m.group(0).strip()
                r.save()
        no_auto = r.st["live"].get("no_auto")
        raise Human("B14-live", (f"The factory cannot drive this run ({no_auto}). " if no_auto else "")
                    + "The live-run plan is ready: " + r.st["live"].get("summary", "") + " The PO runs it on "
                    f"the local X-Verse: `/nivi-live-run {r.req}` (prepare/deploy → arm → `liverun.py stim {r.req} <ID>` "
                    "per scenario → report). Choose 'done' when report.json exists.",
                    [LIVE_DONE] + ([LIVE_RETRY] if r.st["live"].get("driven") and not no_auto else [])
                    + ["Skip runtime tests (recorded as not run)", "Stop here"])
    d = r.decision("B14-runtime")
    if d and d.startswith("Skip"):
        r.st["runtime"] = {"status": "not run (PO decision)", "rows": [t["test"] for t in rows]}
        r.save()
        return DONE
    if d == LIVE_O:
        out = _sim_plan(r)
        r.st["live"] = {"summary": out.strip().splitlines()[-1] if out.strip() else ""}
        r.save()
        return step_runtime(r)
    busy = deployed_running(r)
    if not d or busy:
        later = sorted({q["ecu"] for q in packages(r)["packages"] if not q.get("in_stage")})
        src0 = r.ws / "30-system-verification" / "demo-src" / "demo.sh"
        bad = src0.exists() and BAD_SCRIPT.search(src0.read_text())
        why = ((f" ECUs of later deliveries are not built yet ({', '.join(later)}), so these tests cannot pass in this "
                "delivery: skipping saves the demo writer's session (~1.5 M tokens). The live run (v0.15) costs ~0 tokens when "
                "its plan is cached, ~50 k when the sim agent plans it, and checks what IS built.") if later else "")
        why += (f" The existing demo ({src0}) uses a forbidden command and would be refused." if bad else "")
        run_o, skip_o = "Run the isolated runtime demo (demo writer, Opus, ~1.5 M tokens)", "Skip runtime tests (recorded as not run)"
        ids = [t["test"] for t in rows]
        raise Human("B14-runtime", f"{len(rows)} system test(s) need the X-Verse runtime with CARLA (GPU, fixed ports): "
                    f"{', '.join(ids[:10])}{f' … {ids[-1]}' if len(ids) > 10 else ''}. "
                    + (f"The X-Verse stack is running ({', '.join(busy[:6])}): the live run uses it (the isolated demo would need it stopped)." if busy else
                       "The deployed stack is stopped, so the runtime is free.") + why,
                    ([LIVE_O, skip_o] + ([] if busy else [run_o]) if not later else [skip_o, LIVE_O]) + ["Stop here"])
    demo = Path(r.st.get("demo", ""))
    src = r.ws / "30-system-verification" / "demo-src"
    if demo.name and not (demo / "demo.sh").exists() and not (src / "demo.sh").exists():
        try:
            res = _demo_writer(r, src, rows, sd)
        except Human as h:
            if h.node in PAUSES:
                r.st["decisions"]["B14-runtime"] = d   # a budget stop is not a new question: keep the PO's choice
                r.save()
            raise

        if res["status"] != "done":
            raise Human("B14-runtime", f"The demo sources could not be written: {res.get('summary')}",
                        ["Skip runtime tests (recorded as not run)", "Stop here"])
    if src.exists() and demo.name:
        shutil.copytree(src, demo, dirs_exist_ok=True)
    if not (demo / "demo.sh").exists():
        raise Human("B14-runtime", "The demo bundle has no demo.sh.", ["Skip runtime tests (recorded as not run)", "Stop here"])
    if BAD_SCRIPT.search((demo / "demo.sh").read_text()):
        raise Human("B14-runtime", f"{demo / 'demo.sh'} uses a forbidden command; not running it.",
                    ["Skip runtime tests (recorded as not run)", "Stop here"])
    env = {**os.environ, "OUT": str(demo / "recording"), "PROJECT": f"xvt-{r.feature}"}
    ok = run_script(["bash", str(demo / "demo.sh"), "--record"], demo, env, 60 * 40, demo / "recording" / "demo-run.log")
    log = (demo / "recording" / "demo-run.log").read_text(errors="replace")
    r.st["runtime"] = {"status": "pass" if ok else "fail", "rows": [t["test"] for t in rows], "log": str(demo / "recording")}
    r.save()
    if not ok:
        raise Human("B14-runtime-red", f"The runtime demo failed; log {demo / 'recording/demo-run.log'}.",
                    ["Retry", "Skip runtime tests (recorded as not run)", "Stop here"], log[-1500:])
    return DONE


def step_harvest(r):
    """v0.22 B16: the self-learning step. harvest.py collects what the request proved; the curator stages factory
    knowledge in <ws>/90-harvest (proposal.md, files/knowledge/..., catalogue.yaml). The PO approves it with H2;
    `harvest.py apply` installs it under knowledge/ only. A curator failure never blocks the delivery."""
    hv = r.ws / "90-harvest"
    c = sh([str(SCRIPTS / "harvest.py"), "collect", r.req])
    if c.returncode:
        r.log(f"B16 harvest collect failed: {c.stderr[-300:]}")
        return DONE
    try:
        res = r.llm("curator", "sonnet", "readiness",
                    f"Harvest of {r.req} (`{r.feature}`). Read {hv / 'sources.md'} first, then only what it points to. "
                    f"Workspace: {r.ws}. Factory knowledge (read): {HOME / 'knowledge'}. Write only under {hv}: "
                    "proposal.md, files/knowledge/..., catalogue.yaml (see your role). Then the NIVI-RESULT line.",
                    cwd=r.ws, writes=[hv], add_dirs=[HOME / "knowledge", *map(Path, settings_of(r.req)["references"])])
        r.log(f"B16 harvest: {res.get('status')} - {str(res.get('summary'))[:200]}")
    except Human:
        raise
    except Exception as e:  # noqa: BLE001 — learning is best effort; the delivery does not depend on it
        r.log(f"B16 harvest curator failed: {e}")
    return DONE


def step_docs(r):
    """Evidence summary for H2, generated from the run state and the bundles (facts only, no LLM)."""
    s, out = r.st, []
    out += [f"# Evidence summary: {r.req} · `{r.feature}` · {r.uc_file.name}", "",
            f"Generated {now()} by the orchestrator from `.phaseb/state.yaml` and the run bundles (no LLM). "
            f"Requirements baseline: `{s.get('baseline_req')}`. LLM sessions used: {s['visits']}.", "",
            "## Packages", "", "| Package | Branch | Head | Builder tier / attempt | Review rounds | Last review | Static analysis |",
            "|---|---|---|---|---|---|---|"]
    for k, p in s["packages"].items():
        out.append(f"| {k} | `{p.get('branch')}` | `{str(p.get('head', ''))[:10]}` | {p.get('tier')} / {p.get('attempt')} | "
                   f"{p.get('review_round')} | {p.get('last_review', '—')} | {p.get('sa_report', '—')} |")
    out += ["", "## Runs (latest last; failed runs are kept)", "", "| Kind | Run | Verdict | Bundle |", "|---|---|---|---|"]
    for kind, base in (("integration", "20-ecu-integration/runs"), ("system", "30-system-verification/runs")):
        for x in s["runs"].get(kind, []):
            out.append(f"| {kind} | {x['run']} | {'PASS' if x['pass'] else 'FAIL'} | `{r.ws / base / x['run']}` |")
    for x in s["runs"].get("system", [])[-1:]:
        f = r.ws / "30-system-verification" / "runs" / x["run"] / "results" / "summary.yaml"
        if f.exists():
            fin = system_verdicts(r)      # 0.31.2: the B13 bench row next to its final verdict (B14 wins), never alone
            out += ["", f"### B13 bench run {x['run']} (before the live run; the final verdict is in the table below)", "",
                    "| Test | SYS | B13 bench | Final |", "|---|---|---|---|"]
            out += [f"| {t['test']} | {', '.join(t.get('sys', []))} | {'PASS' if t['pass'] else 'FAIL'} | "
                    f"{(fin.get(t['test']) or {}).get('verdict', '-')} ({(fin.get(t['test']) or {}).get('where', '-')}) |"
                    for t in yaml.safe_load(f.read_text()) or []]
    rt = s.get("runtime")
    sv = system_verdicts(r)
    out += ["", "## Runtime (CARLA) tests", "", f"**{live_evidence(r)[0]}**", "",
            "### Every system test (final verdict; B14 wins over the B13 bench)", "", "| Test | SYS | Verdict | Where |",
            "|---|---|---|---|"] + [f"| {k} | {', '.join(v.get('sys', []))} | {v['verdict']} | {v['where']} |"
                                   for k, v in sorted(sv.items())]
    nr = [k for k, v in sv.items() if v["verdict"] not in ("PASS",)]
    out += ["", f"{sum(v['verdict'] == 'PASS' for v in sv.values())} of {len(sv)} system tests PASS"
            + (f"; not PASS: {', '.join(sorted(nr))}" if nr else "")]
    if rt and rt.get("mode") == "live":                    # v0.15 live run: automatic per-scenario verdicts
        out += ["", f"Live run on the X-Verse ({rt['report']}): "
                + ", ".join(f"{k} {v}" for k, v in rt.get("scenarios", {}).items())]
    sc = r.ws / "10-teams" / "reviews" / "scope-changes.md"
    if sc.exists():
        out += ["", "## Scope changes approved during the run", "", sc.read_text()]
    fa = sorted(r.ws.glob("*/runs/*/failure-analysis.md"))
    if fa:
        out += ["", "## Failures and how they were routed", ""] + [f"- `{f}`" for f in fa]
    out += ["", "## How to check it yourself", "",
            "- Trace (SYS → SWR → tests → results): `90-traceability/trace-v2.md`",
            "- Replay a bundle (no LLM): `<bundle>/replay.sh`  ·  dry run: `--dry-run`",
            f"- Demo bundle: `{s.get('demo', '—')}` (`expected.md`, `recording/`); live CARLA run: `/nivi demo {r.feature}`"]
    sc = sh([sys.executable, str(SCRIPTS / "stepcost.py"), "show", r.req], timeout=120)   # v0.19.11: cost + value
    if sc.returncode == 0 and sc.stdout.strip():
        out += ["", "## Cost and value per step (Phase B)", "", sc.stdout.strip()]
    kg = known_gaps(r.ws)
    if kg:
        out += ["", "## Known gaps accepted by the PO", "", "| test | problem | decided by | at | why |", "|---|---|---|---|---|"]
        out += [f"| {k} | {g.get('pr', '')} | {g.get('by', '')} | {str(g.get('at', ''))[:16]} | {g.get('why', '')} |"
                for k, g in kg.items()]
    (r.ws / "30-system-verification" / "evidence-summary.md").write_text("\n".join(out) + "\n")
    r.log("B15 evidence summary generated (script)")
    delivery(r)
    return DONE


def delivery(r):
    """50-delivery/: specs, per-team patches by ASPICE level and the one-command deploy.sh (script, no LLM)."""
    d = sh([str(SCRIPTS / "delivery.py"), "build", r.req])
    r.log("delivery bundle " + ("written: " + d.stdout.strip().splitlines()[0].split(": ", 1)[-1] + " ("
                                + d.stdout.strip().splitlines()[1] + ")" if d.returncode == 0 else
                                "FAILED: " + (d.stderr or d.stdout).strip()[-300:]))


def step_audit(r):
    uc = uc_tools.parse(r.uc_file)
    integ = r.st["runs"].get("integration", [])[-1:] or [{}]
    # per-test results (v0.7.5, §21.8): JUnit parsed as XML (the old regex read `classname` as the test name, so every
    # result was "unknown"), integration runs first, then each package's latest crew build; whole Bazel targets
    # (py_test / sh_test) count at target level
    cases, targets, _ = results.collect(r.ws)
    checks = {}
    for run in sorted(r.ws.glob("20-ecu-integration/runs/*/results/junit.xml")):
        for m in re.finditer(r"\b([A-Za-z][\w.-]*): (PASS|FAIL)\b", run.read_text(errors="replace")):
            checks[m.group(1)] = m.group(2).lower()
    # 0.31.3: SWE.5 integration tests that need the live runner (KVM, QNX) are run on a bench by the conductor / SIA;
    # their verdicts live in 30-system-verification/evidence/itc-verdicts.yaml ({package: {test: {verdict, evidence}}})
    itcf = r.ws / "30-system-verification" / "evidence" / "itc-verdicts.yaml"
    itc = (yaml.safe_load(itcf.read_text()) or {}) if itcf.exists() else {}
    sysres = {}                     # 0.28.5: final verdicts (B14 live over the B13 bench), "not run" kept as such
    for t, v in sorted(system_verdicts(r).items()):
        word = "pass" if v["verdict"] == "PASS" else "fail" if v["verdict"] == "FAIL" else "not run"
        for sid in v.get("sys", []):
            sysres.setdefault(sid, []).append(f"{t}:{word}")
    rows, gaps = [], []
    # 0.31.3 (REQ-002 H2 v1.1: 11 of 55 SWR were missing): a SYS can be split over several packages (SYS-05: XV-HPC
    # and SCORE-COM); a {sys: package} map kept only the last one, so the other packages' SWR never reached the trace
    pk = {}
    for p_ in packages(r)["packages"]:
        for s_ in p_["sys"]:
            pk.setdefault(s_, []).append(p_)
    listed, all_swr = set(), {}
    for b in [b for b in uc["blocks"] if b["kind"] == "SYS"]:
        for p in pk.get(b["id"]) or [None]:
            if not p or not p.get("in_stage"):
                rows.append(f"| {b['id']} | {p['key'] if p else '—'} | later stage | | | |")
                continue
            trs = uc_tools.parse(r.ws / p["trs"])
            for x in trs["blocks"]:
                if x["kind"] == "SWR":
                    all_swr.setdefault(x["id"], p["key"])
            tf = team_dir(r, p) / "tests.yaml"
            tests = (yaml.safe_load(tf.read_text()) or []) if tf.exists() else []
            for s in [x for x in trs["blocks"] if x["kind"] == "SWR" and b["id"] in x["attrs"].get("Parent", "")]:
                ts = [t for t in tests if t.get("swr") == s["id"]]

                def verdict(t, key=p["key"]):
                    v = results.verdict(t, cases, targets)
                    v = checks.get(t.get("name"), "not run") if v == "unknown" else v
                    b_ = ((itc.get(key) or {}).get(t.get("test")) or {}).get("verdict")
                    return f"{b_.lower()} (bench)" if v == "not run" and b_ in ("PASS", "FAIL") else v
                res = [f"{t['test']}:{verdict(t)}" for t in ts]
                sys_ok = sysres.get(b["id"]) and all(x.endswith(":pass") for x in sysres[b["id"]])
                if not ts:
                    gaps.append(f"{s['id']} has no test")
                elif any(":fail" in x for x in res):    # also "fail (bench)"
                    gaps.append(f"{s['id']}: {', '.join(res)}")
                elif any(x.endswith(":not run") for x in res):
                    gaps.append(f"{s['id']}: {', '.join(res)} (written but not run by the harness or the integration "
                                "step" + ("; the parent SYS passed at system level)" if sys_ok else ")"))
                listed.add(s["id"])
                rows.append(f"| {b['id']} | {p['key']} | {s['id']} | {', '.join(t['test'] for t in ts) or '—'} | "
                            f"{', '.join(res) or '—'} | {', '.join(sysres.get(b['id'], [])) or '—'} |")
    gaps += [f"{s} ({k}) is in no trace row (its Parent names no SYS of the UC)" for s, k in sorted(all_swr.items())
             if s not in listed]
    out = r.ws / "90-traceability" / "trace-v2.md"
    out.write_text(f"# Trace v2 (generated {now()})\n\nUC {r.uc_file.name} · integration run "
                   f"{integ[0].get('run', '—')} · system runs {[s['run'] for s in r.st['runs'].get('system', [])][-1:]}\n\n"
                   "| SYS | Package | SWR | Tests | Integration result | System result |\n|---|---|---|---|---|---|\n"
                   + "\n".join(rows) + "\n\n## Gaps\n\n" + ("\n".join(f"- {g}" for g in gaps) or "none") + "\n")
    r.st["trace_gaps"] = gaps
    r.log(f"B17 audit: trace-v2 written, {len(gaps)} gaps")
    r.save()
    return DONE


def step_h2(r):
    if not r.st.get("disk_released"):
        # v0.13b: the delivery (patches) exists, so the feature's images and cache volumes are not needed any more
        try:
            import diskguard
            diskguard.release(r.feature, out=lambda m: r.log(f"disk: {m}"))
            r.st["disk_released"] = now()
            r.save()
        except Exception as e:  # noqa: BLE001
            r.log(f"disk: release failed ({e}); diskguard.py release {r.feature} by hand")
    head, gaps = live_evidence(r)
    raise Human("H2", f"{head} Phase B finished: review the evidence and approve the release candidate." +
                (" Approving now accepts a feature that was not proven on the vehicle." if gaps else ""),
                ["Approve (H2)", "Return with comments", "Stop here"],
                f"evidence: {r.ws / '30-system-verification/evidence-summary.md'}; trace: "
                f"{r.ws / '90-traceability/trace-v2.md'}; demo: {r.st.get('demo')}; gaps: {r.st.get('trace_gaps')}")


FN = {"B0-prep": step_prep, "B2-architecture": step_architecture, "B1-baseline": step_baseline,
      "B5-crews": step_crews, "B11-integration": step_integration, "B13-system": step_system,
      "B14-runtime": step_runtime, "B15-docs": step_docs, "B16-harvest": step_harvest, "B17-audit": step_audit,
      "B18-guard": lambda r: guard(r) or DONE, "H2": step_h2}


# ── autonomy (v0.8, §21.9): who answers a human node. "human" (default): the PO, via /nivi resume. "autonomous": a
# scripted policy (no LLM, no tokens) answers the nodes it is allowed to, at most AUTO_MAX times per node per run;
# quota stops (usage limit, budgets), merge conflicts, environment faults and anything that would touch the
# deployed X-Verse always stay with the PO. Every automatic decision is logged and kept in state.yaml.
# v0.27.1: B2-blocked (a blocked architect / TRS writer) needs a change by the PO first
NEVER_AUTO = ("crew:", "B2-blocked", "B14-health", "B14-system", *PAUSES, "B11-merge", "B1-baseline-red", "stopped", "B14-live",
              "B13-smoke", "B14-smoke", "B14-deploy")      # P-005: B13-smoke (a real-environment smoke FAIL) = an environment fault
# v0.27.1: options that only make sense after someone changed something (an environment fix, a restart): the policy
# never picks them, and never a plain "Retry" at a `*-red` node (unchanged input = the same red result)
AFTER_A_FIX = re.compile(r"after I fixed|I fixed|I restarted|I deployed|space was freed", re.I)
AUTO_MAX = 1


def ecu_inventory(r):
    """new / modified / existing per ECU, as the PO answered it; a new ECU needs a new repo scaffold and a harness."""
    f = HOME / "requests" / r.req / "settings.yaml"
    e = ((yaml.safe_load(f.read_text()) or {}) if f.exists() else {}).get("ecus") or {}
    return (", ".join(f"{k}: {v}" for k, v in e.items()) + (" (new ECUs: plan a repo scaffold and a harness.yaml)"
            if "new" in e.values() else "")) if e else "(not recorded: read UC §3)"


def settings_of(req):
    """Per-request settings (requests/REQ/settings.yaml) over the factory defaults (config.yaml)."""
    f = HOME / "requests" / req / "settings.yaml"
    s_ = (yaml.safe_load(f.read_text()) or {}) if f.exists() else {}
    return {"flow": s_.get("flow") or CFG.get("flow", "company"), "autonomy": s_.get("autonomy") or CFG.get("autonomy", "human"),
            # v0.11: PO allowances for a dark run (requests/REQ/settings.yaml)
            "auto_h2": s_.get("auto_h2", True),                 # false = H2 always goes to the PO
            "auto_budget_m": float(s_.get("auto_budget_m") or 0),   # M context tokens the policy may add on its own
            # v0.22: clone source, Phase B budget, Studio runs (nivi_state.py settings)
            "source": s_.get("source") or "vnext", "budget_m": float(s_.get("budget_m") or 0),   # v0.26 (P-003): source vnext = the new X-Verse by default
            "studio_runs": s_.get("studio_runs") or "ask",
            "references": [x for x in (s_.get("references") or []) if Path(x).is_dir()]}


def system_verdicts(r):
    """0.28.5 (REQ-002 H2, 2026-11-15: the pack said "pass: SYS-T-01..SYS-T-10" for rows never run, and the trace
    showed SYS-T-07 "fail" from the B13 bench although it PASSED live at B14). One verdict per system test:
    {test: {"verdict": "PASS"|"FAIL"|"NOT RUN (<why>)", "where": "B14 live"|"B14 system row"|"B13 bench"|"-",
    "sys": [...]}}; a B14 verdict wins over the B13 bench one."""
    sd = r.ws / "30-system-verification" / "system-tests"
    tests = (yaml.safe_load((sd / "tests.yaml").read_text()) or []) if (sd / "tests.yaml").exists() else []
    out = {t["test"]: {"verdict": "NOT RUN (" + ("not automated: runtime row for the PO / SIA" if t.get("needs_runtime")
                       else "no verdict recorded") + ")", "where": "-", "sys": list(t.get("sys") or [])}
           for t in tests if isinstance(t, dict) and t.get("test")}
    for x in r.st["runs"].get("system", [])[-1:]:
        f = r.ws / "30-system-verification" / "runs" / x["run"] / "results" / "summary.yaml"
        for t in (yaml.safe_load(f.read_text()) or []) if f.exists() else []:
            e = out.setdefault(t["test"], {"sys": list(t.get("sys") or [])})
            e["verdict"] = f"NOT RUN ({t['not_run']})" if t.get("not_run") else ("PASS" if t.get("pass") else "FAIL")
            e["where"] = "B13 bench"
    # 0.31 (REQ-002 after H2): a row run by its script on the SIA bench / a card environment / a Studio copy keeps its
    # verdict in its evidence folder (tests.yaml `evidence:`, a JSON file with a top-level "verdict"); B14 still wins.
    for t in tests:
        if not (isinstance(t, dict) and t.get("test") and t.get("evidence")):
            continue
        ev = (sd / t["evidence"]).resolve()
        for f in sorted(ev.glob("*.json")) if ev.is_dir() else []:
            try:
                v = json.loads(f.read_text()).get("verdict")
            except (ValueError, AttributeError):
                continue
            if isinstance(v, str) and v:
                e = out.setdefault(t["test"], {"sys": list(t.get("sys") or [])})
                e["verdict"] = "PASS" if v.upper().startswith("PASS") else ("FAIL" if v.upper().startswith("FAIL") else v)
                e["where"] = f"script {t.get('script', '?')} ({t.get('bench', 'bench')})"
                e["evidence"] = t["evidence"]
                break
    rt = r.st.get("runtime") or {}
    for src, where in ((rt.get("scenarios") or {}, "B14 live"), (rt.get("system_rows") or {}, "B14 system row")):
        for k, v in src.items():
            e = out.setdefault(k, {"sys": []})
            v = str(v)
            e["verdict"] = v.upper() if v.upper() in ("PASS", "FAIL") else v
            e["where"] = where
    return out


def live_evidence(r):
    """v0.19.8 (PO 2026-11-10, "no H2 without live evidence"): what the H2 pack must say up front. Returns
    (summary line, gaps). A gap: no live run, a live scenario not PASS, a §13 criterion / scenario without a PASSING
    live verdict, or a live run that was not made on the deployed release candidate."""
    rt = r.st.get("runtime") or {}
    gaps = []
    if not rt or str(rt.get("status", "")).startswith("not run") or not rt.get("scenarios"):
        gaps.append("no live run on X-Verse (B14 not run)")
        return "LIVE EVIDENCE: NONE. The feature was not run on the X-Verse vehicle.", gaps
    sc = rt.get("scenarios") or {}
    bad = sorted(k for k, v in sc.items() if str(v).upper() != "PASS")
    if bad:
        gaps.append(f"{len(bad)} live scenario(s) not PASS: {', '.join(bad[:8])}")
    bench_ok = []
    try:
        import criteria
        f = criteria.uc_facts(r.uc_file)
        want = sorted({str(c.get("scenario")) for c in f.get("criteria", []) if c.get("scenario")}) or \
            sorted(x for x in f.get("scenarios", []) if not str(x).startswith("SYS-T-"))
        ok = {criteria.scenario_of(k, want) for k, v in sc.items() if str(v).upper() == "PASS"}
        # 0.31.2 (REQ-002 H2 v1.1): a §13 scenario whose own row is a bench test (tests.yaml `bench:`, e.g. SYS-T-02
        # "Bench, no CARLA: replay") is covered by its PASSING script verdict on that bench, not by a CARLA drive
        bench_ok = sorted(k for k, v in system_verdicts(r).items() if k in want and k not in ok
                          and v.get("verdict") == "PASS" and str(v.get("where", "")).startswith("script "))
        ok |= set(bench_ok)
        miss = [w for w in want if w not in ok]
        if miss:
            gaps.append(f"§13 scenario(s) without a passing live verdict: {', '.join(miss[:12])}")
    except Exception as e:  # noqa: BLE001
        gaps.append(f"§13 coverage could not be checked: {e}")
    rc = rt.get("release_candidate")
    if not rc:
        gaps.append("the live run was not made on a deployed release candidate (it drove what was deployed before)")
    else:
        cur = rc_shas(r)
        stale = [k for k, v in rc.items() if k in cur and not (cur[k] or "").startswith(str(v))]
        if stale:
            gaps.append(f"the live run was made on an older release candidate ({', '.join(stale)} changed since)")
    head = ("LIVE EVIDENCE: complete (every §13 scenario passed live on the release candidate" +
            (f"; {', '.join(bench_ok)} on its bench as its §13 row specifies" if bench_ok else "") + ")." if not gaps else
            "LIVE EVIDENCE: INCOMPLETE. " + "; ".join(gaps) + ".")
    return head, gaps


def rc_shas(r):
    """The release candidate: the nivi/<feature> commit of every in-stage repo."""
    out = {}
    for p in in_stage(r):
        try:
            out[p["repo"]] = git(clone_of(r, p), "rev-parse", f"nivi/{r.feature}")
        except Exception:  # noqa: BLE001
            out[p["repo"]] = None
    return out


def h2_blockers(r):
    """Reasons an autonomous H2 must wait for the PO (empty = fully green release candidate)."""
    integ = r.st["runs"].get("integration", [])
    last = {}
    for x in integ:
        last[x.get("repo")] = x.get("pass")
    sysr = (r.st["runs"].get("system") or [{}])[-1]
    fails = [g for g in r.st.get("trace_gaps") or [] if ":fail" in g]
    why = ([] if last and all(last.values()) else ["integration not green"]) + \
          ([] if sysr.get("pass") else ["system tests not green"]) + ([f"{len(fails)} failing tests"] if fails else []) + \
          ([f"{len(sysr['not_run'])} system tests not run ({', '.join(sysr['not_run'][:5])})"] if sysr.get("not_run") else [])
    return why + live_evidence(r)[1]          # v0.19.8: the autonomous policy never approves H2 without live evidence


def auto_choice(r, h):
    """The option the policy picks for this node, or None (the PO decides)."""
    if any(h.node == n or h.node.startswith(n) for n in NEVER_AUTO):
        return None
    if h.node == "B13-studio" and settings_of(r.req)["studio_runs"] == "ask":
        return None       # v0.24.3 (REQ-002 02:48): `studio_runs: ask` = the PO confirms; the policy took the desktop
    used = r.st.setdefault("auto_used", {})
    if used.get(h.node, 0) >= AUTO_MAX:
        return None
    opts = [o for o in h.options if not o.startswith("Stop") and not AFTER_A_FIX.search(o)
            and not (h.node.endswith("-red") and o == "Retry")]
    if h.node == "H2":
        return None                                   # H2 is approved through h2() in run(), when h2_blockers() is clean
    if h.node.startswith("B14"):
        return None          # v0.19.8: touches the deployed X-Verse and decides the live evidence: always the PO
    if h.node == "B13-setup":
        return next((o for o in opts if o == "Retry"), None)
    pick = [o for o in opts if not o.startswith(("Accept", "Skip"))]      # never accept unreviewed work by policy
    return pick[0] if pick else None


# ───────────────────────────── v0.19: pinned factory releases (factory_release.py)

def _release_tool():
    sys.path.insert(0, str(SCRIPTS))
    import factory_release
    return factory_release


def pin(r, version=None, why="pin"):
    """Pin the run to a factory release (default: the latest). Only at a gate: never while a run is active."""
    fr = _release_tool()
    v = version or fr.latest()
    if not v:
        return None
    d = fr.path_of(v)
    if not (d / "MANIFEST.json").exists():
        raise SystemExit(f"no factory release {v} (factory_release.py list)")
    old = (r.st.get("factory") or {}).get("version")
    if old != v:
        r.st["factory"] = {"version": v, "path": str(d), "pinned": now(), "why": why}
        r.st.setdefault("factory_history", []).append({"from": old, "to": v, "at": now(), "why": why})
        r.log(f"FACTORY pinned {old or '(live code)'} -> {v} ({why})")
        r.save()
    return v


def exec_pinned(r, argv):
    """Re-execute this command with the pinned release's code (the release links back to the live data)."""
    f = r.st.get("factory") or {}
    if not f.get("path") or os.environ.get("NIVI_NO_PIN"):
        return
    d = Path(f["path"])
    me = Path(__file__).resolve()
    if d.resolve() in me.parents:
        return
    if not (d / "scripts" / "phaseb.py").exists():
        r.log(f"FACTORY release {f.get('version')} missing at {d}; running the live code")
        return
    _release_tool().link_data(d)
    r.log(f"FACTORY exec release {f.get('version')} ({d})")
    env = {**os.environ, "NIVI_HOME": str(d)}
    os.execve(sys.executable, [sys.executable, str(d / "scripts" / "phaseb.py"), *argv], env)


def run(req, until=None):
    r = Run(req)
    if r.st.get("pending") and r.st["pending"]["node"] not in r.st["decisions"]:
        print(f"waiting for a human: {r.st['pending']['question']}")
        return 3
    pend0 = r.st.get("pending")      # v0.27.1 (audit #13): restored when a step crashes after reading its answer
    lock = r.dir / "run.lock"
    if lock_alive(lock):
        print(f"another Phase B run is active (pid {lock.read_text().strip()})")
        return 1
    r.st["pending"] = None
    lock.write_text(str(os.getpid()))
    if r.st.get("error"):          # v0.26.1: a new run clears the old error (the board kept showing a fixed crash)
        r.st["last_error"] = r.st.pop("error")
        r.save()
    hb_stop = threading.Event()
    threading.Thread(target=watchdog, args=(r, hb_stop), daemon=True, name="watchdog").start()   # v0.23.19
    try:
        while True:
            step = next((s for s in STEPS if r.st["steps"].get(s) != "done"), None)
            if step is None:
                return 0
            r.request_state(step, "Phase B")
            r.log(f"== {step}")
            dec0 = dict(r.st["decisions"])      # v0.27.1 (audit #13): answers this step reads (popped by decision())
            try:
                FN[step](r)
            except Rewind:
                r.log("failure routed back to a team package; restarting the crews")
                continue
            except Human as h:
                sset = settings_of(req)
                if sset["autonomy"] == "autonomous" and h.node in ("budget", "token-budget") and sset["auto_budget_m"] > 0:
                    base = r.st.setdefault("auto_budget_base", r.st.get("token_budget", TOKEN_BUDGET))
                    cap = base + sset["auto_budget_m"] * 1e6
                    used = r.st.get("tokens", {}).get("context", 0)
                    ok = (used + 3_000_000 <= cap) if h.node == "token-budget" else (used < cap)
                    if ok:
                        if h.node == "token-budget":
                            r.st["token_budget"] = used + 3_000_000
                        else:
                            r.st["budget"] = r.st["visits"] + 40
                        r.st.setdefault("auto_decisions", []).append({"at": now(), "node": h.node, "choice": "raise",
                                                                      "question": h.question[:300]})
                        r.save()
                        r.log(f"AUTO DECISION {h.node} -> raise (PO allowance +{sset['auto_budget_m']:.0f} M over "
                              f"{base / 1e6:.1f} M; used {used / 1e6:.1f} M)")
                        continue
                if sset["autonomy"] == "autonomous":
                    if h.node == "H2" and sset["auto_h2"] and not h2_blockers(r):
                        r.st["pending"] = {"node": "H2", "question": h.question, "options": h.options,
                                           "context": h.context, "at": now(), "step": step}
                        r.save()
                        r.log("AUTO H2: approving the release candidate (integration, system tests green, no failing test)")
                        h2(req, "NIVI autonomous policy")
                        return 0
                    c_ = auto_choice(r, h)
                    if c_:
                        r.st["auto_used"][h.node] = r.st["auto_used"].get(h.node, 0) + 1
                        r.st["decisions"][h.node] = c_
                        r.st.setdefault("auto_decisions", []).append({"at": now(), "node": h.node, "choice": c_,
                                                                      "question": h.question[:300]})
                        r.save()
                        r.log(f"AUTO DECISION {h.node} -> {c_} (autonomous policy)")
                        continue
                r.st["decisions"].pop(h.node, None)   # v0.23.22: an old, unread answer never answers a new question
                r.st["pending"] = {"node": h.node, "question": h.question, "options": h.options,
                                   "context": h.context, "at": now(), "step": step}
                r.save()
                r.request_state(step, f"waiting: {h.node}")
                r.log(f"HUMAN NODE {h.node}: {h.question}")
                commit_spec_state(r, f"stop at {h.node}")     # v0.27: the base a fast lane CR is compared with
                if step == "H2":
                    return 0
                return 3
            except Exception:
                # v0.27.1 (audit #13): a crash must not lose the answer the step just consumed (it was re-asked
                # after a half-done step, e.g. a deploy): put back what was popped, and the question it answered
                lost = {k: v for k, v in dec0.items() if k not in r.st["decisions"]}
                if lost:
                    r.st["decisions"].update(lost)
                    if pend0 and pend0.get("node") in lost:
                        r.st["pending"] = pend0
                    r.log(f"ERROR in {step}: kept the consumed answer(s) {sorted(lost)} for the next start")
                raise
            r.st["steps"][step] = "done"
            r.save()
            if until and step == until:
                return 0
    except Exception as e:  # noqa: BLE001
        r.st["error"] = {"at": now(), "message": str(e)[:3000]}
        r.save()
        r.log(f"ERROR: {e}")
        try:                                            # v0.27.1 (audit #18): the fast lane base also on ERROR
            commit_spec_state(r, "stop at ERROR")
        except Exception as e2:  # noqa: BLE001
            r.log(f"spec state not committed: {e2}")
        return 1
    finally:
        hb_stop.set()
        (r.dir / "heartbeat.json").unlink(missing_ok=True)
        lock.unlink(missing_ok=True)


def status(req):
    r = Run(req)
    s = r.st
    t = s.get("tokens", {})
    fv = (s.get("factory") or {}).get("version") or "live code (not pinned)"
    print(f"{req} · feature {r.feature} · factory {fv} · LLM visits {s['visits']}/{s.get('budget', LIM.get('max_llm_visits', 80))} · context tokens "
          f"{t.get('context', 0) / 1e6:.1f} M / {s.get('token_budget', TOKEN_BUDGET) / 1e6:.0f} M · output {t.get('output', 0) / 1e3:.0f} k")
    for st in STEPS:
        print(f"  {st:<16} {s['steps'].get(st, '-')}")
    for k, p in s["packages"].items():
        print(f"  package {k}: {p.get('phase')} (tier {p.get('tier')}, attempt {p.get('attempt')}, review {p.get('review_round')})")
    for kind in ("integration", "system"):
        for x in s["runs"].get(kind, []):
            print(f"  {kind} run {x['run']}: {'PASS' if x['pass'] else 'FAIL'}")
    if s.get("demo"):
        print(f"  demo bundle: {s['demo']}")
    if s.get("error"):
        print(f"  ERROR: {s['error']['message'][:500]}")
    if s.get("pending"):
        p = s["pending"]
        print(f"\nWAITING ({p['node']}): {p['question']}\n  options: " + " | ".join(p["options"]))
        if p.get("context"):
            print(f"  context: {p['context'][:800]}")
    alive = lock_alive(r.dir / "run.lock")          # v0.27.1 (audit #16): a stale lock is not a running Phase B
    print(f"\nrunning: {'yes' if alive else 'no'} · log: {r.dir / 'run.log'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for c in ("start", "run", "status"):
        p = sp.add_parser(c)
        p.add_argument("req")
        if c == "run":
            p.add_argument("--until")
        if c in ("start", "run"):
            p.add_argument("--host", choices=["claude", "kiro"],
                           help="Kiro edition: who runs the LLM sessions (kept for the run; default claude)")
    p = sp.add_parser("decide"); p.add_argument("req"); p.add_argument("--choice", required=True); p.add_argument("--note")
    p = sp.add_parser("answer", help="v0.23.14: answer a team question (as the board does)")
    p.add_argument("req"); p.add_argument("--node", required=True); p.add_argument("--choice", required=True)
    p.add_argument("--by", default="PO (CLI)"); p.add_argument("--instruction", default=""); p.add_argument("--label")
    p = sp.add_parser("h2"); p.add_argument("req"); p.add_argument("--by", required=True)
    p = sp.add_parser("replay"); p.add_argument("bundle"); p.add_argument("--dry-run", action="store_true")
    p = sp.add_parser("check-arch"); p.add_argument("req")
    p = sp.add_parser("ecu-bench", help="v0.17: the teams' ECU bench tests on the live X-Verse (virtual bench)")
    p.add_argument("req"); p.add_argument("--into", help="live run folder (default: the newest)")
    p.add_argument("--lifecycle", action="store_true", help="also tests that kill/stop the PO's ECU (PO's OK)")
    p.add_argument("--only", nargs="+", help="test file stems to re-run (e.g. ITC-154 ITC-155); others keep their verdict")
    p.add_argument("--twin", action="store_true", help="v0.19: run on the factory's isolated twin (xvtwin.py up first)")
    p = sp.add_parser("widen", help="next rollout stage (S0 -> S1 -> S2): put more packages in stage, rerun from B2")
    p.add_argument("req"); p.add_argument("--stage", required=True, choices=["S1", "S2"])
    p.add_argument("--packages", nargs="+", required=True, help="package keys to add to the stage")
    p = sp.add_parser("reopen"); p.add_argument("req"); p.add_argument("--package", required=True)
    p.add_argument("--feedback", required=True)
    p.add_argument("--phase", choices=["build", "tests"], default=None,
                   help="default: tests for a `Lane: fast` CR, else build. tests: CHANGE re-entry; the test writer adapts the frozen tests, then a green check")
    p = sp.add_parser("known-gap", help="v0.19.16: record a test the PO accepts as a known gap (never routed)")
    p.add_argument("req"); p.add_argument("--test", required=True); p.add_argument("--pr", default="")
    p.add_argument("--why", required=True); p.add_argument("--by", required=True)
    p = sp.add_parser("sysrows", help="v0.28.4: re-run B14's live system rows at the next start (B14..B18 again)")
    p.add_argument("req")
    p = sp.add_parser("pin", help="v0.19: pin the run to a factory release (default: the latest); only at a gate")
    p.add_argument("req"); p.add_argument("--version")
    a = ap.parse_args()
    if a.cmd in ("start", "run") and a.host:
        r_ = Run(a.req)
        if a.host == "kiro" and not llm_host.available():
            sys.exit(f"--host kiro: `{llm_host.KIRO_BIN}` is not on PATH (install Kiro CLI, then `kiro-cli login`)")
        r_.st["host"] = a.host
        r_.save()
        r_.log(f"HOST {a.host}")
    if a.cmd in ("start", "run"):
        r_ = Run(a.req)
        fp = (r_.st.get("factory") or {}).get("path")
        if r_.st.get("host") == "kiro" and fp and not os.environ.get("NIVI_NO_PIN") and \
                not (Path(fp) / "scripts" / "llm_host.py").exists():
            sys.exit(f"this run is pinned to factory release {r_.st['factory'].get('version')}, which predates the Kiro "
                     "host and would run its sessions on Claude Code: start with NIVI_NO_PIN=1 (live code)")
    if a.cmd == "run":
        exec_pinned(Run(a.req), sys.argv[1:])
        sys.exit(run(a.req, a.until))
    if a.cmd == "pin":
        r = Run(a.req)
        lk = r.dir / "run.lock"
        if lock_alive(lk):                  # v0.27.1 (audit #16)
            sys.exit("a Phase B run is active: the factory version changes only at a gate (when it stops)")
        lk.unlink(missing_ok=True)          # v0.23.19: a lock left by a stopped process is not an active run
        print(f"{a.req}: factory {pin(r, a.version, 'phaseb.py pin') or '(no release: live code)'}")
        return
    if a.cmd == "start":
        r = Run(a.req)
        # v0.27.1 (audit #16): every start without a live run moves the pin to the latest release (not only the first
        # start); pin() logs a change as FACTORY pinned old -> new
        if not lock_alive(r.dir / "run.lock"):
            v_ = pin(r, why="start" if r.st.get("factory") else "first start")
            r.log(f"START factory {v_ or '(no release: live code)'}")
        logf = open(r.dir / "run.log", "a")
        subprocess.Popen([sys.executable, __file__, "run", a.req], stdout=logf, stderr=subprocess.STDOUT,
                         start_new_session=True, cwd=str(r.ws))
        print(f"Phase B started in the background for {a.req}; log {r.dir / 'run.log'}; `phaseb.py status {a.req}`")
    elif a.cmd == "status":
        status(a.req)
    elif a.cmd == "answer":
        r = Run(a.req)
        if not lock_alive(r.dir / "run.lock"):     # v0.27.1 (audit #19): nobody would read the inbox now
            p_ = r.st.get("pending") or {}
            sys.exit(f"refused: Phase B is not running, so the answer would not be picked up. "
                     + (f"Answer the pending node with `phaseb.py decide {a.req} --choice ...` ({p_.get('node')}), "
                        if p_ else "") + f"or `phaseb.py start {a.req}` first and answer the team question then")
        q = (r.st.get("team_questions") or {}).get(a.node) or sys.exit(f"no open team question {a.node}")
        m = [o for o in q["options"] if o == a.choice] or [o for o in q["options"] if o.lower().startswith(a.choice.lower())]
        if len(m) != 1:
            sys.exit(f"choice must be one of {q['options']}")
        (r.dir / "inbox").mkdir(exist_ok=True)
        f = r.dir / "inbox" / f"{int(time.time() * 1000)}.json"
        f.write_text(json.dumps({"node": a.node, "choice": m[0], "by": a.by, "at": now(), "instruction": a.instruction,
                                 "label": a.label}))
        print(f"{a.req}: {a.node} -> {m[0]} (Phase B picks it up within 10 s)")
    elif a.cmd == "decide":
        r = Run(a.req)
        if lock_alive(r.dir / "run.lock"):          # v0.27.1 (audit #16): the live run's next save would drop it
            sys.exit("refused: Phase B is running; answer a team question with `phaseb.py answer`, or wait for the stop")
        p = r.st.get("pending") or sys.exit("nothing is pending")
        if a.choice not in p["options"]:
            m = [o for o in p["options"] if o.lower().startswith(a.choice.lower())]
            if len(m) != 1:
                sys.exit(f"choice must be one of {p['options']}")
            a.choice = m[0]
        if a.choice.startswith("Stop"):
            print("stopped; nothing else changes")
            return
        r.st["decisions"][p["node"]] = a.choice
        if p["node"] == "budget":
            r.st["budget"] = r.st["visits"] + 40
        if p["node"] == "token-budget":
            r.st["token_budget"] = r.st.get("tokens", {}).get("context", 0) + 3_000_000
        r.st["pending"]["decided"] = a.choice
        r.save()
        print(f"{a.req}: {p['node']} -> {a.choice}; continue with `phaseb.py start {a.req}`")
    elif a.cmd == "h2":
        h2(a.req, a.by)
    elif a.cmd == "widen":
        r = Run(a.req)
        if lock_alive(r.dir / "run.lock"):          # v0.27.1 (audit #16)
            sys.exit("refused: Phase B is running; widen at a human node or after it stopped")
        f = r.ws / "10-teams" / "packages.yaml"
        pk = yaml.safe_load(f.read_text())
        keys = {p["key"] for p in pk["packages"]}
        bad = [k for k in a.packages if k not in keys]
        if bad:
            sys.exit(f"unknown package(s) {bad}; known: {sorted(keys)}")
        prev = pk.get("stage", CFG.get("stage"))
        pk["stage"] = a.stage
        for p in pk["packages"]:
            if p["key"] in a.packages:
                p["in_stage"] = True
        f.write_text(yaml.safe_dump(pk, sort_keys=False, allow_unicode=True))
        # packages already done keep their state; the new ones get crews. B2 restarts at the scripted check, then a
        # full B3 review of the widened stage (the existing TRS files are kept; missing ones get a TRS writer).
        done = [p["key"] for p in pk["packages"] if p.get("in_stage") and (r.ws / p["trs"]).exists()
                and "#### SWR-" in (r.ws / p["trs"]).read_text()]
        r.st.setdefault("stages", []).append({"from": prev, "to": a.stage, "added": a.packages, "at": now()})
        r.st["loops"]["arch"] = {"round": 0, "phase": "check" if len(done) == len(in_stage(r)) else "trs",
                                 "trs_done": done, "feedback": None}
        for s_ in STEPS[STEPS.index("B2-architecture"):]:
            r.st["steps"][s_] = "pending"
        r.st["pending"], r.st["runtime"] = None, None
        reset_run_loops(r, system=True)   # v0.27.1 (audit #17): the widened stage starts its loops and gates fresh
        r.save()
        r.log(f"WIDEN {prev} -> {a.stage}: +{a.packages}")
        print(f"{a.req}: stage {prev} -> {a.stage}, in stage: {[p['key'] for p in in_stage(r)]}; "
              f"run `phaseb.py start {a.req}`")
    elif a.cmd == "sysrows":
        r = Run(a.req)
        if nivi_paths.lock_alive(r.dir / "run.lock"):
            sys.exit("Phase B is running: wait until it stops")
        if not r.st.get("runtime"):
            sys.exit("no B14 runtime verdict yet")
        r.st["decisions"]["B14-system"] = SYSROWS_RERUN
        for s_ in ("B14-runtime", "B15-docs", "B16-harvest", "B17-audit", "B18-guard"):
            if s_ in r.st["steps"]:
                r.st["steps"][s_] = "pending"
        r.st.pop("pending", None)
        r.st.pop("error", None)
        r.log("SYSROWS: B14 live system rows re-run at the next start (B14..B18 again)")
        r.save()
        print(f"{a.req}: live system rows re-run at the next start; run `phaseb.py start {a.req}`")
    elif a.cmd == "known-gap":
        if re.search(r"autonomous", a.by, re.I):
            sys.exit("refused: accepting a known gap is the PO's decision")
        ws = Run(a.req).ws
        f = ws / "30-system-verification" / "known-gaps.yaml"
        gl = [g for g in (yaml.safe_load(f.read_text()) or [] if f.exists() else []) if g.get("test") != a.test]
        gl.append({"test": a.test, "pr": a.pr, "why": a.why, "by": a.by, "at": now()})
        f.write_text(yaml.safe_dump(gl, sort_keys=False, allow_unicode=True))
        print(f"{a.req}: {a.test} accepted as a known gap by {a.by} ({f})")
    elif a.cmd == "reopen":
        r = Run(a.req)
        # v0.25.3 (REQ-002 XV-HPC 13:37: a reopen written while Phase B ran was overwritten by the running process's
        # next save, and the package was silently skipped): refuse while a run is live
        lk = r.dir / "run.lock"
        if lock_alive(lk):                          # v0.27.1 (audit #16)
            sys.exit(f"refused: Phase B is running (pid {lk.read_text().strip()}); a reopen now would be overwritten. "
                     f"Wait for a human node or stop the run, then reopen")
        if a.package not in r.st["packages"]:
            sys.exit(f"unknown package; known: {list(r.st['packages'])}")
        fbp = Path(a.feedback) if Path(a.feedback).is_absolute() else r.ws / a.feedback
        fbt = fbp.read_text() if fbp.exists() else ""
        a.phase, fast, refusal = reopen_phase(fbt, a.phase)
        if refusal:
            sys.exit(f"refused: {a.feedback} {refusal} `fastlane.py check {a.req} --cr changes/CR-nnn.md`, then "
                     f"`phaseb.py reopen {a.req} --package {a.package} --feedback changes/CR-nnn.md` (phase tests)")
        if fast:
            import fastlane
            why_, key_ = fastlane.check(a.req, str(fbp.relative_to(r.ws)) if fbp.is_relative_to(r.ws) else a.feedback)
            if why_ or key_ != a.package:
                sys.exit("refused: fast lane check failed:\n" + "\n".join(f"- {w}" for w in why_ or
                                                                          [f"the TRS change is in {key_}, not {a.package}"]))
        if a.phase == "tests":
            reset_package(r.st["packages"][a.package], **{"phase": "tests", "cr_reopen": True, "cr": Path(a.feedback).stem,
                                                "feedback": f"CHANGE {a.feedback}: update the frozen tests to the "
                                                            f"changed SWR verification criteria in the TRS; keep every "
                                                            f"test ID; do not touch the implementation"})
        else:
            reset_package(r.st["packages"][a.package], **{"phase": "build", "tier": "opus",
                                                "feedback": f"problem report: {a.feedback}"})
        for s in STEPS[STEPS.index("B5-crews"):]:
            r.st["steps"][s] = "pending"
        r.st["pending"] = None
        reset_run_loops(r)                # v0.27.1 (audit #17): new work, fresh B11/B13/B14 loops; disk release again
        r.save()
        r.log(f"REOPEN {a.package}: back to {a.phase}: {a.feedback}")   # v0.19.12: the board shows why
        commit_spec_state(r, f"reopen {a.package} ({a.feedback})")
        if not lock_alive(r.dir / "run.lock"):     # v0.27: a stale lock of a stopped run no longer blocks the pin
            pin(r, why=f"reopen {a.package}")
        print(f"{a.req}: {a.package} reopened; run `phaseb.py start {a.req}`")
    elif a.cmd == "replay":
        sys.exit(replay(Path(a.bundle), a.dry_run))
    elif a.cmd == "ecu-bench":
        r = Run(a.req)
        dest = Path(a.into) if a.into else (sorted((r.ws / "30-system-verification" / "live").glob("2*/")) or [None])[-1]
        if dest is None:
            sys.exit("no live run folder: run the live run first (liverun.py drive)")
        res = ecu_bench_live(r, dest, lifecycle=a.lifecycle, only=a.only, twin=a.twin)
        print(res or "no ECU bench tests in the packages of this stage")
    elif a.cmd == "check-arch":
        r = Run(a.req)
        fill_copy_checksums(r)
        errs = check_packages(r) or check_architecture(r)
        print("\n".join(f"- {e}" for e in errs) if errs else "ARCHITECTURE CHECK PASS")
        sys.exit(1 if errs else 0)


def h2(req, by):
    r = Run(req)
    if (r.st.get("pending") or {}).get("node") != "H2":
        sys.exit("H2 is not pending")
    ver = uc_tools.parse(r.uc_file)["control"].get("Version", "1.0")
    uc_id = r.uc_file.stem.split("-")[0] + "-" + r.uc_file.stem.split("-")[1]
    tag = f"BL-RC-{uc_id}-v{ver}"
    for p in in_stage(r):
        # v1.3: the code repos are the user's ~/autoverse repos: no tags there (a `git push --tags` would publish them);
        # the baseline is a private ref outside refs/tags
        git(clone_of(r, p), "update-ref", f"refs/nivi/tags/{tag}", f"nivi/{r.feature}")
    specs = r.ws.parent
    git(specs, "add", "-A")
    # v0.27.1 (audit #18): the H2 commit is a Phase B spec state too (the base of the next fast lane CR)
    git(specs, "commit", "-m", f"{uc_id} v{ver} release candidate approved (H2) [NIVI {req}] {SPEC_STATE_TAG}",
        check=False)
    git(specs, "tag", "-f", tag)
    sh([str(SCRIPTS / "nivi_state.py"), "approve", req, "--gate", "H2", "--by", by, "--baseline", tag, "--version", ver])
    sh([str(SCRIPTS / "nivi_state.py"), "set", req, "--state", "baselined", "--step", "H2-approved", "--note", tag])
    sh([str(SCRIPTS / "nivi_state.py"), "registry", "upsert", "--feature", r.feature, "--state", "baselined",
        "--uc-version", ver])
    r.st["steps"]["H2"] = "done"
    r.st["pending"] = None
    r.save()
    delivery(r)     # again, now marked as the approved release candidate
    commit_spec_state(r, f"after H2 ({tag})")      # v0.27.1 (audit #18): what delivery() wrote, if anything
    print(f"H2 approved by {by}: local tag {tag} in specs and clones. Nothing pushed; promotion only on your command.")
    try:                                   # v0.19: a feature that changed a platform leaves a candidate behind
        import nivi_platform
        for pid, pv in (nivi_platform.pins(r.ws) or {}).items():
            if isinstance(pv, dict) and pv.get("status") == "candidate":
                print(f"PLATFORM: {pid} v{pv['version']} is a candidate of this feature. Certify it with every consumer "
                      f"feature, then release it (your decision): nivi_platform.py certify {pid} {pv['version']} && "
                      f"nivi_platform.py release {pid} {pv['version']} --by \"<you>\"")
                r.log(f"PLATFORM candidate {pid} v{pv['version']} awaits certify + PO release")
    except Exception as e:                 # noqa: BLE001
        print(f"platform note skipped: {e}")


def replay(bundle, dry):
    m = yaml.safe_load((bundle / "manifest.yaml").read_text())
    feature = m["feature"]
    root = guard_path(nivi_paths.TRYOUT / "replay" / m["run"])
    ok = True
    for rp in m["repos"]:
        if "sha" not in rp:
            print(f"system bundle: rerun with `docker compose -p xvt-{feature}-replay -f {bundle / 'system-tests/compose.yaml'}`"
                  " and the scripts in system-tests/ (images must still exist)")
            continue
        has = sh(["git", "-C", rp["clone"], "cat-file", "-e", rp["sha"]]).returncode == 0
        print(f"{rp['repo']} @ {rp['sha'][:10]}: {'present' if has else 'MISSING'} in {rp['clone']}")
        ok &= has
        if dry or not has:
            continue
        dest = root / rp["repo"]
        if dest.exists():
            shutil.rmtree(dest)
        sh(["git", "clone", "--no-hardlinks", "-q", rp["clone"], str(dest)], check=True)
        sh(["git", "-C", str(dest), "remote", "set-url", "--push", "origin", "DISABLED"])
        sh(["git", "-C", str(dest), "checkout", "-q", rp["sha"]], check=True)
        lfs = Path(rp["clone"]) / ".git" / "lfs"
        if lfs.exists():
            shutil.copytree(lfs, dest / ".git" / "lfs", dirs_exist_ok=True,
                            copy_function=lambda s, d: None if Path(d).exists() else shutil.copy2(s, d))
            sh(["git", "-C", str(dest), "lfs", "checkout"])
        out = bundle / "replays" / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        b = sh([str(SCRIPTS / "harness.py"), "build", "--feature", feature, "--clone", str(dest), "--harness",
                rp["harness"], "--tag", "replay", "--log", str(out / "build.log")])
        t = sh([str(SCRIPTS / "harness.py"), "test", "--feature", feature, "--harness", rp["harness"], "--tag",
                "replay", "--out", str(out)]) if b.returncode == 0 else b
        print(t.stdout.strip().splitlines()[-1] if t.stdout.strip() else "build failed")
        rec = (bundle / "results" / "summary.json")
        if rec.exists() and (out / "summary.json").exists():
            a, bb = json.loads(rec.read_text()), json.loads((out / "summary.json").read_text())
            print(f"recorded: {a.get('tests')} tests, {a.get('failures')} failures · replay: {bb.get('tests')} tests, "
                  f"{bb.get('failures')} failures · {'SAME' if a.get('failed') == bb.get('failed') else 'DIFFERENT'}")
        ok &= t.returncode == 0
    return 0 if ok else 1


if __name__ == "__main__":
    main()
