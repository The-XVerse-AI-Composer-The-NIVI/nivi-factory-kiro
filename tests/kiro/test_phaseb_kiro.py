"""Kiro edition: Phase B on the Kiro host (scripts/llm_host.py + phaseb.llm --host kiro).

The real Kiro CLI is not needed: a stand-in `kiro-cli` (NIVI_KIRO_BIN) reads the custom agent phaseb.llm generated,
runs its PreToolUse hook the way Kiro does (payload on stdin, exit 2 blocks) and answers with a NIVI-RESULT line.
What this proves: the session wiring, the permissions, the parsing, and that the guard blocks the payload shapes it
knows and fails closed on the ones it does not. What it cannot prove: the exact payloads the real Kiro CLI sends (not
documented), or how a Kiro model behaves in a role; that needs a real run (README, "Phase B on Kiro").

  python3 -m unittest tests.kiro.test_phaseb_kiro -v
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

NIVI = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(NIVI / "scripts"))
import llm_host  # noqa: E402

FAKE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    """Stand-in for `kiro-cli chat --v3 --no-interactive --agent NAME --model M ... PROMPT`."""
    import json, os, subprocess, sys
    from pathlib import Path
    a = sys.argv[1:]
    assert a[:3] == ["chat", "--v3", "--no-interactive"], a
    name, model, prompt = a[a.index("--agent") + 1], a[a.index("--model") + 1], a[-1]
    agent = json.loads((Path(os.environ["KIRO_HOME"]) / "agents" / f"{name}.json").read_text())
    sysprompt = Path(agent["prompt"][len("file://"):]).read_text()
    hook = agent["hooks"][0]
    assert hook["trigger"] == "PreToolUse"
    def pre(tool, inp):      # Kiro: payload on stdin, cwd = project root, exit 2 = blocked
        r = subprocess.run(hook["action"]["command"], shell=True, cwd=os.getcwd(), text=True, capture_output=True,
                           input=json.dumps({"hook_event_name": "PreToolUse", "cwd": os.getcwd(), "session_id": "s",
                                             "tool_name": tool, "tool_input": inp}))
        return r.returncode
    ws = os.environ["FAKE_WS"]
    rc = {"write_in": pre("fs_write", {"command": "create", "path": ws + "/ok.txt", "file_text": "x"}),
          "write_out": pre("fs_write", {"command": "create", "path": "/etc/nivi-test", "file_text": "x"}),
          "push": pre("execute_bash", {"command": "git push origin main"}),
          "frozen": pre("str_replace", {"path": ws + "/tests/t.py", "old_str": "a", "new_str": "b"}),
          "no_path": pre("fs_write", {"command": "create", "file_text": "x"}),
          "unknown_tool": pre("code", {"path": ws + "/ok.txt"}),
          "secret_v2": pre("fs_read", {"operations": [{"mode": "Line", "path": ws + "/.env"}]}),
          "kiro_config": pre("fs_write", {"command": "create", "path": ws + "/.kiro/hooks/evil.json"}),
          "read_in": pre("read_file", {"path": ws + "/ok.txt"})}
    if os.environ.get("FAKE_LIMIT"):
        print('{"type":"runError","data":{"sessionId":null,"stage":"model","message":"monthly credits exhausted",'
              '"errorType":"ThrottlingException"}}', file=sys.stderr)
        sys.exit(1)
    print("\x1b[32m> working…\x1b[0m")
    print("NIVI-RESULT: " + json.dumps({"status": "done", "summary": "fake kiro session", "rc": rc, "model": model,
                                        "tools": agent["tools"], "rules": agent["permissions"]["rules"],
                                        "sys_ok": "ROLE-MARKER" in sysprompt}))
''').lstrip()


class HostAndAgent(unittest.TestCase):
    def test_host_precedence(self):
        with mock.patch.dict(os.environ, {"NIVI_LLM_HOST": ""}):
            self.assertEqual(llm_host.host_of({}, {}), "claude")
            self.assertEqual(llm_host.host_of({}, {"llm_host": "kiro"}), "kiro")
            self.assertEqual(llm_host.host_of({"host": "claude"}, {"llm_host": "kiro"}), "claude")
        with mock.patch.dict(os.environ, {"NIVI_LLM_HOST": "kiro"}):
            self.assertEqual(llm_host.host_of({}, {"llm_host": "claude"}), "kiro")
        with self.assertRaises(SystemExit):
            llm_host.host_of({"host": "gpt"}, {})

    def test_models_and_shell_rules(self):
        cfg = {"models": {"opus": "claude-opus-5-5"}, "kiro_models": {"opus": "claude-opus-5.5"}}
        self.assertEqual(llm_host.kiro_model("opus", cfg), "claude-opus-5.5")
        self.assertEqual(llm_host.kiro_model("claude-opus-5-5", cfg), "claude-opus-5.5")
        self.assertEqual(llm_host.shell_rules(["Read", "Bash(git diff:*)", "Bash(pwd)", "Bash(/x/notes.py:*)"]),
                         ["/x/notes.py", "/x/notes.py *", "git diff", "git diff *", "pwd"])

    def test_read_only_agent_cannot_write(self):
        a = llm_host.kiro_agent("n", "sw-reviewer", "/s.md", "m", ["Bash(git diff:*)"], ["/w"], ["/w"], True,
                                "/g.py", {"NIVI_WRITE_ROOTS": "", "NIVI_DENY_PATHS": ""})
        self.assertNotIn("write", a["tools"])
        self.assertNotIn("fs_write", [r["capability"] for r in a["permissions"]["rules"]])
        self.assertFalse(a["includeMcpJson"])
        self.assertIn("/g.py", a["hooks"][0]["action"]["command"])
        self.assertEqual(a["hooks"][0]["matcher"], "*")
        self.assertIn("NIVI_GUARD_HOST=kiro", a["hooks"][0]["action"]["command"])

    def test_parse(self):
        j = llm_host.parse_kiro("\x1b[1mhi\x1b[0m\nNIVI-RESULT: {\"status\": \"done\"}\n", "", 0)
        self.assertEqual(j["result"], "hi\nNIVI-RESULT: {\"status\": \"done\"}\n")
        self.assertFalse(j["is_error"])
        j = llm_host.parse_kiro("", '{"type":"runError","data":{"message":"x","errorType":"ThrottlingException"}}', 1)
        self.assertTrue(j["limit"])
        j = llm_host.parse_kiro("", "error: prompt too large, context window limit reached", 1)
        self.assertIsNone(j["limit"], "a context-window error is not a usage limit (it must not loop)")


class PhaseBSessionOnKiro(unittest.TestCase):
    """The real phaseb.llm, host kiro, against the stand-in Kiro CLI."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.ws = self.tmp / "ws"
        (self.ws / "tests").mkdir(parents=True)
        fake = self.tmp / "kiro-cli"
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.env = mock.patch.dict(os.environ, {"NIVI_KIRO_BIN": str(fake), "KIRO_HOME": str(self.tmp / "kiro"),
                                                "FAKE_WS": str(self.ws), "NIVI_LLM_HOST": ""})
        self.env.start()
        self.bin0, llm_host.KIRO_BIN = llm_host.KIRO_BIN, str(fake)
        import phaseb
        self.pb = phaseb
        roles = self.tmp / "home" / "roles"
        roles.mkdir(parents=True)
        (roles / "_common.md").write_text("common\n")
        (roles / "builder.md").write_text("ROLE-MARKER builder\n")
        (roles / "sw-reviewer.md").write_text("ROLE-MARKER reviewer\n")
        self.patches = [mock.patch.object(phaseb, "HOME", self.tmp / "home"), mock.patch.object(phaseb, "sh"),
                        mock.patch.object(phaseb, "disk_ok")]
        for p in self.patches:
            p.start()
        r = object.__new__(phaseb.Run)
        r.req, r.feature, r.ws = "REQ-T", "t", self.ws
        r.dir = self.ws / ".phaseb"
        r.dir.mkdir()
        r.sf = r.dir / "state.yaml"
        r.st = {"req": "REQ-T", "visits": 0, "created": "now", "host": "kiro"}
        self.r = r

    def tearDown(self):
        llm_host.KIRO_BIN = self.bin0
        for p in self.patches:
            p.stop()
        self.env.stop()

    def test_builder_session(self):
        res = self.r.llm("builder", "sonnet", "build", "build it", cwd=self.ws, writes=[self.ws],
                         deny=[self.ws / "tests"], bash=["Bash(make:*)"])
        self.assertEqual(res["status"], "done", res)
        self.assertTrue(res["sys_ok"], "the role file is the agent's prompt")
        self.assertEqual(res["model"], self.pb.CFG["kiro_models"]["sonnet"])
        self.assertEqual(res["rc"], {"write_in": 0, "write_out": 2, "push": 2, "frozen": 2, "no_path": 2,
                                     "unknown_tool": 2, "secret_v2": 2, "kiro_config": 2, "read_in": 0},
                         "golden-rule guard, failing closed on what it cannot read")
        self.assertIn("write", res["tools"])
        shell = next(r for r in res["rules"] if r["capability"] == "shell")["match"]
        self.assertIn("make *", shell)
        self.assertNotIn("make*", shell, "no `makex`: a prefix needs a word boundary")
        write = next(r for r in res["rules"] if r["capability"] == "fs_write")["match"]
        facts = self.ws / "10-teams" / "shared"          # the shared facts file is part of every write area
        self.assertEqual(write, sorted([str(self.ws), f"{self.ws}/**", str(facts), f"{facts}/**"]),
                         "fs_write only on the write area (not the read-only add_dirs)")
        self.assertNotIn("\x1b", res["text"])
        self.assertEqual(list((self.tmp / "kiro" / "agents").glob("*.json")), [], "the session agent is removed")

    def test_read_only_reviewer(self):
        res = self.r.llm("sw-reviewer", "sonnet", "review", "review it", cwd=self.ws, read_only=True)
        self.assertEqual(res["status"], "done", res)
        self.assertNotIn("write", res["tools"])
        self.assertNotIn("fs_write", [r["capability"] for r in res["rules"]])
        self.assertEqual(res["rc"]["write_in"], 2, "the guard refuses every write of a read-only role")
        self.assertEqual(res["rc"]["read_in"], 0)

    def test_no_kiro_cli_is_a_human_node(self):
        llm_host.KIRO_BIN = str(self.tmp / "missing-kiro-cli")
        with self.assertRaises(self.pb.Human) as c:
            self.r.llm("builder", "sonnet", "build", "x", cwd=self.ws, writes=[self.ws])
        self.assertEqual(c.exception.node, "kiro-cli")
        self.assertEqual(self.r.st["visits"], 0)

    def test_agent_removed_when_launch_fails(self):
        bad = self.tmp / "broken-kiro-cli"
        bad.write_text("#!/nonexistent/interpreter\n")
        bad.chmod(0o755)
        llm_host.KIRO_BIN = str(bad)
        with self.assertRaises(OSError):
            self.r.llm("builder", "sonnet", "build", "x", cwd=self.ws, writes=[self.ws])
        self.assertEqual(list((self.tmp / "kiro" / "agents").glob("*.json")), [])

    def test_usage_limit_pauses_the_run(self):
        os.environ["FAKE_LIMIT"] = "1"
        try:
            with self.assertRaises(self.pb.Human) as c:
                self.r.llm("builder", "sonnet", "build", "build it", cwd=self.ws, writes=[self.ws])
            self.assertEqual(c.exception.node, "usage-limit")
            self.assertEqual(self.r.st["visits"], 0, "a limit is not a spent visit")
        finally:
            del os.environ["FAKE_LIMIT"]


if __name__ == "__main__":
    unittest.main()
