#!/usr/bin/env python3
"""PreToolUse hook for every headless factory agent (golden rule, design §0).

Blocks (exit 2, reason on stderr, which the agent sees):
  - any write (Write / Edit / MultiEdit / NotebookEdit) outside NIVI_WRITE_ROOTS (colon-separated);
  - any write under NIVI_DENY_PATHS (e.g. the frozen test paths for the builder);
  - (v0.12) any Read / Grep / Glob / write of a secret file (keystore, key, .env) and Bash that prints or copies one;
  - Bash that mentions ~/autoverse, pushes, retags non-try-out images, or uses git worktree / checkout of
    another repo, and Bash that is not in the role's allowlist is already refused by Claude Code itself;
  - (v0.20, rule 1b) any write into the X-Verse vNext workspace, and Bash that changes it (git write commands,
    rm / mv / redirection into it). Reading it and running the `xdl` tool through xdl_bridge.py stay allowed.
Paths come from scripts/nivi_paths.py (config.yaml), so the guard works on any PC and clone location.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nivi_paths  # noqa: E402

HOME = str(Path.home())


def block(msg):
    print(f"NIVI golden rule: {msg}", file=sys.stderr)
    sys.exit(2)


# Kiro edition: Kiro CLI tool ids (V3 and V2 names) -> the Claude Code names the rules below use. A Kiro session
# (scripts/llm_host.py) sets NIVI_GUARD_HOST=kiro; there the guard FAILS CLOSED: an unknown tool, or a file tool whose
# path it cannot read, is blocked (exit 2), because Kiro does not document the tool_input fields of its built-in tools.
KIRO_TOOLS = {"read_file": "Read", "fs_read": "Read", "read": "Read", "fsRead": "Read",
              "list_directory": "Glob", "file_search": "Glob", "glob": "Glob",
              "grep_search": "Grep", "grep": "Grep",
              "fs_write": "Write", "fs_append": "Write", "str_replace": "Edit", "delete_file": "Write",
              "write": "Write", "fsWrite": "Write",
              "execute_bash": "Bash", "execute_cmd": "Bash", "run_command": "Bash", "shell": "Bash"}
PATH_KEYS = ("file_path", "path", "filePath", "file", "target", "target_file", "dir_path", "directory")


def kiro_paths(inp):
    """Every file path a Kiro tool input names: path-like keys, `paths: [...]`, V2 `operations: [{path}]`."""
    out = [inp[k] for k in PATH_KEYS if isinstance(inp.get(k), str) and inp.get(k)]
    for k in ("paths", "files", "image_paths"):
        if isinstance(inp.get(k), list):
            out += [x for x in inp[k] if isinstance(x, str) and x]
    for op in inp.get("operations") or []:
        if isinstance(op, dict):
            out += kiro_paths(op)
    return out


ev = json.load(sys.stdin)
tool, inp = ev.get("tool_name", ""), ev.get("tool_input", {}) or {}
KIRO = os.environ.get("NIVI_GUARD_HOST") == "kiro"
roots = [Path(r).expanduser().resolve() for r in os.environ.get("NIVI_WRITE_ROOTS", "").split(":") if r]
deny = [Path(r).expanduser().resolve() for r in os.environ.get("NIVI_DENY_PATHS", "").split(":") if r]
autoverse = nivi_paths.AUTOVERSE.resolve()
vnext = nivi_paths.VNEXT_WS.resolve()

if KIRO or tool in KIRO_TOOLS:
    if tool not in KIRO_TOOLS:
        if KIRO:
            block(f"tool {tool!r} is not one the factory knows on Kiro (fail closed)")
    else:
        kind, paths = KIRO_TOOLS[tool], kiro_paths(inp)
        if kind == "Bash":
            inp = {"command": inp.get("command") or inp.get("cmd") or ""}
            if KIRO and not inp["command"]:
                block("shell call without a readable command (fail closed)")
        elif not paths:
            if kind in ("Write", "Edit"):     # a read with no path reads the session's cwd, which the rules allow
                block(f"{tool}: no readable file path in its input (fail closed)")
        else:
            for extra in paths[1:]:          # one call, several files: every one passes the same rules
                r = subprocess.run([sys.executable, __file__], input=json.dumps(
                    {"tool_name": tool, "tool_input": {"path": extra}}), capture_output=True, text=True)
                if r.returncode == 2:
                    print(r.stderr.strip(), file=sys.stderr)
                    sys.exit(2)
            inp = {"file_path": paths[0], "path": paths[0], **({"pattern": paths[0]} if kind == "Glob" else {})}
        tool = kind
    if tool in ("Write", "Edit") and os.environ.get("NIVI_READ_ONLY") == "1":
        block("this role is read-only: it writes nothing (its review goes in its answer)")
    if tool in ("Write", "Edit") and re.search(r"(^|/)\.(kiro|claude)(/|$)", str(inp.get("file_path", ""))):
        block("agents never write Kiro / Claude configuration (.kiro/, .claude/): it would change later sessions")

SECRET = re.compile(r"\.(keystore|jks|p12|pem|key)\b|(^|/)(\.env|google-services\.json)\b", re.I)   # v0.12
spath = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or
            (inp.get("pattern") if tool == "Glob" else "") or "")     # Grep: its path only, never its search pattern
if tool in ("Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "Grep", "Glob") and SECRET.search(spath):
    block(f"secrets (keystores, keys, .env) are never read or written by agents ({spath})")
if tool == "Bash" and re.search(r"\b(cat|less|head|tail|xxd|od|strings|base64|cp|mv|scp|keytool|openssl)\b[^|;&]*"
                                r"\.(keystore|jks|p12|pem)\b", inp.get("command", ""), re.I):
    block("secrets (keystores, keys) are never read, copied or inspected by agents")

if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
    p = Path(inp.get("file_path") or inp.get("notebook_path") or "").expanduser().resolve()
    if p == autoverse or autoverse in p.parents:
        block(f"never write inside ~/autoverse ({p})")
    if p == vnext or vnext in p.parents:
        block(f"never write inside the X-Verse vNext workspace ({p}); write XDL into your own output folder")
    if roots and not any(p == r or r in p.parents for r in roots):
        block(f"{p} is outside this role's write area: {', '.join(map(str, roots))}")
    for d in deny:
        if p == d or d in p.parents:
            block(f"{p} is protected for this role (e.g. tests frozen for the builder)")
elif tool == "Bash":
    c = inp.get("command", "")
    if re.search(r"(~|\$HOME|" + re.escape(HOME) + r")/autoverse\b", c) or str(autoverse) in c:
        block("Bash must not touch ~/autoverse; read code from the try-out clone")
    ws_forms = {str(vnext), str(nivi_paths.VNEXT_WS), "~/xverse-ws", "$XVERSE_WS", "${XVERSE_WS}"}
    if any(w in c for w in ws_forms) and re.search(
            r"\bgit\b[^|;&]*?\s(commit|checkout|switch|reset|stash|clean|rebase|merge|pull|add|rm|mv|tag|branch\s+-[dDmM])\b|"
            r"\b(rm|mv|cp|rsync|touch|mkdir|chmod|tee|sed\s+-i|truncate)\b|>", c):
        block("Bash must not change the X-Verse vNext workspace (rule 1b); read it, or use xdl_bridge.py")
    if re.search(r"\b(git\s+push|docker\s+push|git\s+worktree|gh\s+)|promote\.py", c):
        block("push / promote / worktree / gh are not allowed for factory agents")
    if re.search(r"\bdocker\s+(tag|rmi|image\s+rm|compose|run|build)\b", c) and "xverse-tryout/" not in c:
        block("docker build / run / tag only via the harness, with xverse-tryout/* images")
sys.exit(0)
