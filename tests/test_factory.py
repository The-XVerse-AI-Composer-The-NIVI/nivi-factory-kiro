#!/usr/bin/env python3
"""NIVI Factory regression suite (v0.19). No LLM, no network; Docker only with NIVI_SLOW=1.

Run: tests/run.sh  (factory_release.py cut refuses to cut a release when this fails)

Groups
  S  static invariants of the orchestrator (AST): every human node has a way forward, send-back paths reset the loop
     counters, nothing writes the stash shared with ~/autoverse, every script compiles
  B  behaviour of the state machine through the real CLI on a throw-away factory home (reopen, decide, pin/exec)
  R  releases: cut, immutability, pin, exec of the pinned code
  L  spec tools: the lint rules on the fixture UC
  P  recorded evidence of real runs: the bundles still name commits that exist (replay --dry-run); NIVI_SLOW=1 also
     rebuilds and retests them in Docker and compares the verdicts
"""
import ast
import json
import re
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

LIVE = Path(__file__).resolve().parents[1]
SCRIPTS = LIVE / "scripts"
PHASEB = SCRIPTS / "phaseb.py"
SRC = PHASEB.read_text()
TREE = ast.parse(SRC)
sys.path.insert(0, str(SCRIPTS))


def funcs():
    return {n.name: n for n in ast.walk(TREE) if isinstance(n, ast.FunctionDef)}


def load_phaseb():
    import importlib.util
    spec = importlib.util.spec_from_file_location("phaseb_under_test", PHASEB)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sh(*cmd, env=None, cwd=None):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, env=env, cwd=cwd)


def fake_phaseb_run():
    """v0.27.1 (audit #16): a live process that looks like a Phase B run (`phaseb.py` in its command line); a lock
    of any other pid (e.g. pytest's own) no longer counts as a live run."""
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "phaseb.py", "run"])


# ───────────────────────────── S: static invariants

class S_Static(unittest.TestCase):
    def test_S1_every_human_node_has_a_way_forward(self):
        """A human node whose only option is 'Stop here' is a dead end (REQ-001 2026-11-10, SCORE-COM)."""
        dead = []
        for n in ast.walk(TREE):
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Human":
                opts = n.args[2] if len(n.args) > 2 else next((k.value for k in n.keywords if k.arg == "options"), None)
                if isinstance(opts, ast.List) and all(isinstance(e, ast.Constant) for e in opts.elts):
                    if not [e.value for e in opts.elts if not str(e.value).startswith("Stop")]:
                        dead.append(n.lineno)
        self.assertEqual(dead, [], f"human nodes with only 'Stop here' at lines {dead}")

    def test_S2_send_back_paths_reset_all_counters(self):
        """Outside the crew loop, a package goes back to tests/build only through reset_package()."""
        allowed = {"_crew", "config_crew", "return_to_tests", "reset_package"}
        bad = []
        for name, f in funcs().items():
            if name in allowed:
                continue
            for n in ast.walk(f):
                if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "update" and n.args \
                        and isinstance(n.args[0], ast.Dict):
                    keys = {k.value for k in n.args[0].keys if isinstance(k, ast.Constant)}
                    if "phase" in keys:
                        bad.append(f"{name}:{n.lineno}")
        self.assertEqual(bad, [], f"package send-back without reset_package(): {bad}")
        pb = load_phaseb()
        for c in ("tests_round", "tests_fails", "attempt", "review_round", "test_returns"):
            self.assertIn(c, pb.PACKAGE_COUNTERS)

    def test_S3_no_shared_stash(self):
        """Clones are worktrees of ~/autoverse: refs/stash is the user's (constitution rule 1)."""
        for f in SCRIPTS.glob("*.py"):
            t = f.read_text()
            self.assertNotIn('"stash", "push"', t, f.name)
            self.assertNotIn("stash push", t.replace("`git stash push -u`", ""), f.name)
        self.assertLessEqual(SRC.count('"stash", "pop"'), 1, "only the legacy pop of pre-v0.19 runs may remain")
        self.assertIn('if wref is True else wip_restore', SRC)

    def test_S4_never_push_or_touch_baseline_images(self):
        import re
        for f in [*SCRIPTS.glob("*.py"), *SCRIPTS.glob("*.sh")]:
            t = f.read_text()
            self.assertIsNone(re.search(r'"git",\s*"push"|"docker",\s*"push"', t), f"{f.name} pushes")
            if f.name != "diskguard.py":          # the only owner of image removal (factory images only)
                self.assertIsNone(re.search(r'"docker",\s*"rmi"', t), f"{f.name} removes images")

    def test_S5_scripts_compile(self):
        with tempfile.TemporaryDirectory() as d:
            for f in SCRIPTS.glob("*.py"):
                py_compile.compile(str(f), cfile=str(Path(d) / (f.name + "c")), doraise=True)

    def test_S6_decisions_handled_for_every_option(self):
        """Each option offered at a crew node starts with a prefix the crew code acts on."""
        handled = ("Give the test writer", "Accept", "Give the builder", "Add these paths", "One more round", "Retry",
                   "Stop")
        for n in ast.walk(funcs()["_crew"]):
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Human" and isinstance(n.args[2], ast.List):
                for e in n.args[2].elts:
                    if isinstance(e, ast.Constant):
                        self.assertTrue(e.value.startswith(handled), f"unhandled option {e.value!r} at {n.lineno}")

    def test_S7_xdl_studio_skill_for_xdl_repos(self):
        """v0.20: a repo with XDL files or the Studio backend gets the xdl-studio skill; a plain repo does not."""
        pb = load_phaseb()
        with tempfile.TemporaryDirectory() as t:
            plain, xdl, studio = (Path(t) / n for n in ("plain", "xdl", "studio"))
            (xdl / "xdl").mkdir(parents=True)
            (xdl / "xdl" / "system.xdl.yaml").write_text("kind: System\n")
            (studio / "services" / "studio-api").mkdir(parents=True)
            plain.mkdir()
            self.assertNotIn("xdl-studio", pb.skills_of(plain))
            self.assertIn("xdl-studio", pb.skills_of(xdl))
            self.assertIn("xdl-studio", pb.skills_of(studio))


# ───────────────────────────── B / R: behaviour on a throw-away factory home

PKG = "ecu-a/sw-xverse-app/sw-app-x/NA"


class Home:
    """A factory home in a temp dir: code linked from the live factory, own config, requests and workspace."""

    def __init__(self):
        self.d = Path(tempfile.mkdtemp(prefix="nivi-test-"))
        for x in ("scripts", "roles", "skills", "templates", "harness"):
            (self.d / x).symlink_to(LIVE / x)
        (self.d / "VERSION").write_text("9.9.9\n")
        cfg = yaml.safe_load((LIVE / "config.yaml").read_text())
        cfg.setdefault("paths", {})["tryout_root"] = str(self.d / "tryout")
        (self.d / "config.yaml").write_text(yaml.safe_dump(cfg))
        for x in ("requests/REQ-T", "journal", "registry", "tryout/feat/specs/001/.phaseb"):
            (self.d / x).mkdir(parents=True, exist_ok=True)
        self.ws = self.d / "tryout/feat/specs/001"
        (self.d / "requests/REQ-T/state.yaml").write_text(yaml.safe_dump(
            {"id": "REQ-T", "feature": "feat", "workspace": str(self.ws), "state": "building", "step": "B5-crews"}))
        self.state({"req": "REQ-T", "feature": "feat", "created": "2026-01-01T00:00:00+00:00",
                    "steps": {s: "done" for s in ("B0-prep", "B2-architecture", "B1-baseline", "B5-crews")},
                    "packages": {PKG: {"phase": "done", "tests_round": 2, "tests_fails": 1, "attempt": 3,
                                       "review_round": 3, "test_returns": 3, "tier": "sonnet"}},
                    "visits": 0, "pending": None, "decisions": {}, "loops": {}, "runs": {}})
        self.env = {**os.environ, "NIVI_HOME": str(self.d), "NIVI_LIVE_HOME": str(self.d)}

    def state(self, st=None):
        f = self.ws / ".phaseb/state.yaml"
        if st is not None:
            f.write_text(yaml.safe_dump(st, sort_keys=False))
        return yaml.safe_load(f.read_text())

    def pb(self, *args):
        return sh(sys.executable, self.d / "scripts/phaseb.py", *args, env=self.env)

    def close(self):
        for p in self.d.rglob("*"):
            if not p.is_symlink():
                try:
                    p.chmod(0o755 if p.is_dir() else 0o644)
                except OSError:
                    pass
        shutil.rmtree(self.d, ignore_errors=True)


class B_Behaviour(unittest.TestCase):
    def setUp(self):
        self.h = Home()

    def tearDown(self):
        self.h.close()

    def test_B1_reopen_tests_resets_every_counter(self):
        fb = self.h.ws / "PR-T.md"
        fb.write_text("problem")
        p = self.h.pb("reopen", "REQ-T", "--package", PKG, "--phase", "tests", "--feedback", fb)
        self.assertEqual(p.returncode, 0, p.stderr)
        ps = self.h.state()["packages"][PKG]
        self.assertEqual(ps["phase"], "tests")
        for c in ("tests_round", "tests_fails", "attempt", "review_round", "test_returns"):
            self.assertEqual(ps[c], 0, c)
        self.assertTrue(ps["cr_reopen"])
        self.assertEqual(self.h.state()["steps"]["B5-crews"], "pending")

    def test_B2_reopen_build_resets_every_counter(self):
        fb = self.h.ws / "PR-T.md"
        fb.write_text("problem")
        self.assertEqual(self.h.pb("reopen", "REQ-T", "--package", PKG, "--feedback", fb).returncode, 0)
        ps = self.h.state()["packages"][PKG]
        self.assertEqual((ps["phase"], ps["tier"], ps["test_returns"], ps["review_round"]), ("build", "opus", 0, 0))

    def test_B3_decide_accepts_the_new_crew_options(self):
        st = self.h.state()
        st["pending"] = {"node": f"crew:{PKG}", "question": "q", "step": "B5-crews",
                         "options": ["Give the test writer 3 more rounds", "Accept the tests as they are (I take ownership)",
                                     "Stop here"]}
        self.h.state(st)
        p = self.h.pb("decide", "REQ-T", "--choice", "Give the test writer")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.h.state()["decisions"][f"crew:{PKG}"], "Give the test writer 3 more rounds")

    def test_B4_reset_package_helper(self):
        pb = load_phaseb()
        ps = {"tests_round": 4, "tests_fails": 2, "attempt": 3, "review_round": 3, "test_returns": 4, "x": 1}
        pb.reset_package(ps, phase="tests")
        self.assertEqual({k: ps[k] for k in pb.PACKAGE_COUNTERS}, {k: 0 for k in pb.PACKAGE_COUNTERS})
        self.assertEqual((ps["phase"], ps["x"]), ("tests", 1))

    def test_B5_wip_park_and_restore_never_touch_the_shared_stash(self):
        pb = load_phaseb()
        d = self.h.d / "repo"
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        sh("git", "init", "-q", d / "main", env=env)
        (d / "main/a.txt").write_text("a\n")
        (d / "main/.gitignore").write_text("ignored\n")
        sh("git", "-C", d / "main", "add", "-A", env=env)
        sh("git", "-C", d / "main", "commit", "-qm", "init", env=env)
        sh("git", "-C", d / "main", "worktree", "add", "-q", d / "wt", "-b", "nivi/t", env=env)
        wt = d / "wt"
        (wt / "a.txt").write_text("changed\n")
        (wt / "new.txt").write_text("new\n")
        (wt / "ignored").write_text("keep\n")
        ref = pb.wip_save(wt, "builder pkg 1")
        self.assertTrue(ref.startswith("refs/nivi-wip/"))
        self.assertEqual(pb.changed_files(wt, "HEAD"), [])
        self.assertTrue((wt / "ignored").exists())
        pb.wip_restore(wt, ref)
        self.assertEqual(sorted(pb.changed_files(wt, "HEAD")), ["a.txt", "new.txt"])
        self.assertEqual(sh("git", "-C", d / "main", "stash", "list").stdout, "")
        self.assertEqual(sh("git", "-C", d / "main", "for-each-ref", "refs/nivi-wip").stdout, "")


class R_Releases(unittest.TestCase):
    def setUp(self):
        self.h = Home()
        self.fr = [sys.executable, self.h.d / "scripts/factory_release.py"]

    def tearDown(self):
        self.h.close()

    def rel(self, *a):
        return sh(*self.fr, *a, env={**self.h.env, "NIVI_SKIP_SUITE": "1"})

    def test_R1_cut_is_immutable_and_verifiable(self):
        p = self.rel("cut", "--version", "9.9.9", "--force")
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        d = self.h.d / "releases/9.9.9"
        self.assertTrue((d / "scripts/phaseb.py").is_file() and not (d / "scripts").is_symlink())
        self.assertTrue((d / "requests").is_symlink() and (d / "config.yaml").is_symlink())
        self.assertEqual(self.rel("verify", "9.9.9").returncode, 0)
        self.assertNotEqual(self.rel("cut", "--version", "9.9.9", "--force").returncode, 0, "re-cut must be refused")
        f = d / "roles/builder.md"
        f.chmod(0o644)
        f.write_text(f.read_text() + "tampered\n")
        self.assertNotEqual(self.rel("verify", "9.9.9").returncode, 0, "a modified release must fail verify")

    def test_R2_pin_and_exec_the_pinned_code(self):
        self.assertEqual(self.rel("cut", "--version", "9.9.9", "--force").returncode, 0)
        p = self.h.pb("pin", "REQ-T")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.h.state()["factory"]["version"], "9.9.9")
        self.assertIn("factory 9.9.9", self.h.pb("status", "REQ-T").stdout)
        st = self.h.state()                       # a pending node: `run` returns at once (exit 3)
        st["pending"] = {"node": "x", "question": "q", "options": ["Go", "Stop here"], "step": "B5-crews"}
        self.h.state(st)
        p = self.h.pb("run", "REQ-T")
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("FACTORY exec release 9.9.9", (self.h.ws / ".phaseb/events.log").read_text())

    def test_R3_pin_refused_while_a_run_is_active(self):
        self.assertEqual(self.rel("cut", "--version", "9.9.9", "--force").returncode, 0)
        fake = fake_phaseb_run()
        try:
            (self.h.ws / ".phaseb/run.lock").write_text(str(fake.pid))
            self.assertNotEqual(self.h.pb("pin", "REQ-T").returncode, 0)
        finally:
            fake.kill()
            fake.wait()


# ───────────────────────────── L: spec tools

class L_Lint(unittest.TestCase):
    def test_L1_fixture_uc_rules(self):
        p = sh(SCRIPTS / "uc_tools.py", "lint", LIVE / "tests/fixtures/UC-900-sample.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("11 errors, 0 warnings", p.stdout)   # v0.19.23: no team on a SYS (was CLS-05)
        for rule in ("CLS-08", "VER-01", "INC-01", "INC-03", "EARS-01", "VER-03"):
            self.assertIn(f"| {rule} |", p.stdout)
        self.assertNotIn("| SYS-01 |", p.stdout, "SYS-01 is the clean block of the fixture")


# ───────────────────────────── C: executable §13 criteria (criteria.py) · T: test lint · X: trace library

FIX = LIVE / "tests/fixtures/criteria"


class C_Criteria(unittest.TestCase):
    def test_C1_fixture_criteria_lint_clean(self):
        p = sh(SCRIPTS / "criteria.py", "lint", FIX / "UC-901-criteria.md")
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("3 criteria, 0 errors", p.stdout)

    def test_C2_lint_rules(self):
        import criteria
        d = Path(tempfile.mkdtemp())
        t = (FIX / "UC-901-criteria.md").read_text().replace(
            "- {id: C-01-b,", "- {id: C-x, req: SYS-99, scenario: S9, key: adas/nope, check: reaches, value: 1}\n"
            "- {id: C-y, req: SYS-01, scenario: S1, key: adas/aeb/status, check: reaches, value: PANIC}\n"
            "- {id: C-z, req: SYS-01, scenario: S1, key: adas/aeb/status, check: max, value: 2}\n"
            "- {id: C-01-b,")
        (d / "UC-902.md").write_text(t)
        rules = {r for _, r, _ in criteria.lint(d / "UC-902.md")}
        for r in ("CRT-04", "CRT-05", "CRT-06", "CRT-08", "CRT-10"):
            self.assertIn(r, rules)
        (d / "UC-903.md").write_text(t.split("```yaml")[0])          # no block: warning only
        self.assertEqual([(s, r) for s, r, _ in criteria.lint(d / "UC-903.md")], [("warning", "CRT-00")])
        shutil.rmtree(d)

    def test_C3_judge_windows_and_enums(self):
        import criteria
        res, not_run = criteria.judge(FIX / "UC-901-criteria.md", FIX)
        v = {r["criterion"]: (r["mark"], r["verdict"]) for r in res}
        self.assertEqual(v["C-01-seq"], ("S1-50", "PASS"))
        self.assertEqual(v["C-01-lvl"], ("S1-50", "PASS"))
        self.assertEqual(v["C-01-b"], ("S1b", "FAIL"), "S1b is its own scenario, not S1")
        self.assertEqual(not_run, [])
        self.assertEqual(criteria.scenario_of("S1-30", ["S1", "S1b"]), "S1")
        self.assertEqual(criteria.scenario_of("S1b", ["S1", "S1b"]), "S1b")
        self.assertEqual(criteria.scenario_of("S8c", ["S1", "S8"]), "S8")

    def test_C4_liverun_uses_the_shared_judge(self):
        import criteria
        import liverun
        self.assertIs(liverun.evaluate, criteria.evaluate)

    def test_C5_uc_tools_check_runs_the_criteria_lint(self):
        p = sh(SCRIPTS / "uc_tools.py", "check", LIVE / "tests/fixtures/UC-900-sample.md")
        self.assertIn("CRT-00", p.stdout)


def lint_repo(home):
    """A fake ECU clone: sources print 'Started aeb' and 'aeb exited, restarting'; bench samples print 0x0bbb."""
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    c = home / "clone"
    (c / "src").mkdir(parents=True)
    (c / "src/entrypoint.sh").write_text('echo "Started aeb"\necho "aeb exited, restarting"\n')
    (c / "tests/container").mkdir(parents=True)
    (c / "tests/container/BAD.sh").write_text(
        'logs=$(docker logs adas)\n'
        'grep -q "AEB engine warmed up" <<<"$logs" || fail\n'          # TL-02 guessed text
        'RE_STATUS="${RE_STATUS:-0x0BBB}"\n'                           # TL-03 case (no grep -i anywhere)
        '/usr/local/bin/aeb_probe in 5\n'                              # TL-01 probe never built
        '[[ $rc -eq 137 ]] && fail\n'                                  # TL-04 kill code
        'xvbench.py sniff score-adas --seconds 10 | grep -c 30600 -ge 1\n'   # TL-05 capture, no stimulus
        'echo "vehicle/control/made_up_key"\n'                         # TL-06 (quoted key)
        'echo "adas/aeb/does_not_exist"\n'
        'sleep 5\n')                                                   # TL-07
    (c / "tests/container/GOOD.sh").write_text(
        'logs=$(docker logs adas)\ngrep -q "Started aeb" <<<"$logs" || fail\n'
        'grep -qi "0x0BBB" <<<"$logs" || fail\n')
    sh("git", "init", "-q", c, env=env)
    sh("git", "-C", c, "add", "-A", env=env)
    sh("git", "-C", c, "commit", "-qm", "init", env=env)
    (home / "cache/bench-samples").mkdir(parents=True, exist_ok=True)
    (home / "cache/bench-samples/score-adas.md").write_text("| SUBSCRIBE_ACK | 0x0bbb | 0x0001 |\nStarted aeb (PID: 23)\n")
    return c


class T_TestLint(unittest.TestCase):
    def setUp(self):
        self.h = Home()
        self.c = lint_repo(self.h.d)

    def tearDown(self):
        self.h.close()

    def lint(self, f, stage="review"):
        p = sh(sys.executable, SCRIPTS / "testlint.py", "--clone", self.c, "--stage", stage, "--ecu", "score-adas",
               "--files", f, env=self.h.env)
        return p, {ln.split()[1] for ln in p.stdout.splitlines() if ln.startswith(("ERROR", "WARNING"))}

    def test_T1_bad_test_trips_every_rule(self):
        p, rules = self.lint("tests/container/BAD.sh")
        self.assertEqual(p.returncode, 1)
        import nivi_paths    # v0.20: TL-06 needs the signal catalog; a PC without the KB skips that rule
        expect = ["TL-01", "TL-02", "TL-03", "TL-04", "TL-05", "TL-07"]
        expect += ["TL-06"] if nivi_paths.SIGNAL_CATALOG_JSON.is_file() else []
        for r in expect:
            self.assertIn(r, rules, p.stdout)

    def test_T2_good_test_is_clean(self):
        p, rules = self.lint("tests/container/GOOD.sh")
        self.assertEqual((p.returncode, rules), (0, set()), p.stdout)

    def test_T3_tests_stage_does_not_judge_text_the_code_will_print(self):
        p, rules = self.lint("tests/container/BAD.sh", "tests")
        self.assertNotIn("TL-02", rules)
        self.assertIn("TL-01", rules)

    def test_T4_suppression_comment(self):
        f = self.c / "tests/container/BAD.sh"
        f.write_text(f.read_text().replace('|| fail\nRE_', '|| fail  # testlint: ok TL-02 SWR-999 text\nRE_', 1))
        _, rules = self.lint("tests/container/BAD.sh")
        self.assertNotIn("TL-02", rules)


    def test_T5_wiring_test_required_per_entry_point(self):   # v0.23.12 TL-09
        hz = self.c / "harness.yaml"
        hz.write_text("entry_points:\n  - {id: card-x, what: the Studio card}\n")
        ty = self.c / "tests.yaml"
        ty.write_text("- {test: UT-01, swr: SWR-01, file: tests/container/GOOD.sh, name: GOOD, level: SWE.4}\n")
        args = (sys.executable, SCRIPTS / "testlint.py", "--clone", self.c, "--tests-yaml", ty, "--harness", hz, "--files")
        p = sh(*args, env=self.h.env)
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("TL-09", p.stdout)
        name = next(w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", (self.c / "tests/container/GOOD.sh").read_text()))
        ty.write_text(f"- {{test: IT-01, swr: SWR-01, file: tests/container/GOOD.sh, name: {name}, level: SWE.5, wiring: card-x}}\n")
        p = sh(*args, env=self.h.env)
        self.assertEqual(p.returncode, 0, p.stdout)
        hz.write_text("repo: x\n")              # no entry points declared: no wiring rule
        ty.write_text("[]\n")
        self.assertEqual(sh(*args, env=self.h.env).returncode, 0)


class T_QuickLevel(unittest.TestCase):         # v0.23.12 two test levels
    def test_Q1_quick_cmd_and_fallback(self):
        sys.path.insert(0, str(SCRIPTS))
        import harness
        self.assertEqual(harness.quick_cmd({"quick": {"cmd": "pytest a"}, "test": {"cmd": "pytest"}}), "pytest a")
        self.assertEqual(harness.quick_cmd({"quick": "pytest b"}), "pytest b")
        self.assertIsNone(harness.quick_cmd({"test": {"cmd": "pytest"}}))

    def test_Q2_orchestrator_checks_stay_full(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        # agents get quick=True; every check the orchestrator runs itself (sh(harness_cmd(...))) has no quick
        self.assertEqual(len(re.findall(r"HARNESS = `\{harness_cmd\(r, p, quick=True\)\}`", src)), 3)
        for m in re.findall(r"sh\(harness_cmd\(([^)]*)\)\)", src):
            self.assertNotIn("quick", m)

class X_Traces(unittest.TestCase):
    def test_X1_harvest_and_replay(self):
        h = Home()
        try:
            shutil.copy(FIX / "UC-901-criteria.md", h.ws / "UC-901-criteria.md")
            run = h.ws / "30-system-verification/live/20260101-000000-t"
            run.mkdir(parents=True)
            for f in ("zenoh.jsonl", "marks.jsonl"):
                shutil.copy(FIX / f, run / f)
            (run / "report.json").write_text(json.dumps({"scenarios": {"S1-50": "PASS", "S1b": "FAIL"}}))
            tr = [sys.executable, h.d / "scripts/traces.py"]
            p = sh(*tr, "harvest", "REQ-T", env=h.env)
            self.assertIn("+2 traces", p.stdout, p.stderr)
            self.assertIn("+0 traces", sh(*tr, "harvest", "REQ-T", env=h.env).stdout, "harvest is idempotent")
            lib = h.ws / "40-traces"
            self.assertTrue((lib / "S1-50--20260101-000000-t/zenoh.jsonl.gz").exists())
            p = sh(*tr, "replay", "REQ-T", env=h.env)               # golden only: S1-50
            self.assertEqual(p.returncode, 0, p.stdout)
            p = sh(*tr, "replay", "REQ-T", "--all", env=h.env)      # S1b breaks C-01-b
            self.assertEqual(p.returncode, 1, p.stdout)
        finally:
            h.close()


class Y_SpecSimAndSweeps(unittest.TestCase):
    def test_Y1_spec_simulation_judges_the_uc_criteria(self):
        h = Home()
        try:
            shutil.copy(FIX / "UC-901-criteria.md", h.ws / "UC-901-criteria.md")
            shutil.copytree(FIX / "specsim", h.ws / "05-spec-sim")
            p = sh(sys.executable, h.d / "scripts/specsim.py", "run", "REQ-T", env=h.env)
            rep = json.loads((h.ws / "05-spec-sim/run/report.json").read_text())
            self.assertEqual(rep["scenarios"]["S1"], "PASS", p.stdout)
            self.assertFalse(rep["outcomes"]["S1"]["collision"])
            # the fixture UC says "never BRAKE_FULL in S1b" but the model brakes: the spec sim shows the conflict
            self.assertEqual(rep["scenarios"]["S1b"], "FAIL")
            self.assertEqual(p.returncode, 1)
            (h.ws / "05-spec-sim/model.py").write_text("import os\nINPUTS={}\nOUTPUTS=[]\nclass Model: pass\n")
            self.assertEqual(sh(sys.executable, h.d / "scripts/specsim.py", "run", "REQ-T", env=h.env).returncode, 2,
                             "a model with forbidden imports is refused")
        finally:
            h.close()

    def test_Y2_sweep_expansion_and_xosc(self):
        import scenarios
        import xml.dom.minidom
        vs = scenarios.expand([{"id": "S8c", "sweep": {"drive.speed_kmh": [30, 50], "stimulus.target": ["vehicle", "walker"]},
                                "stimulus": {"type": "carla", "target": "vehicle", "distance_m": 60}}])
        self.assertEqual([v["id"] for v in vs], ["S8c-v30-vehicle", "S8c-v30-walker", "S8c-v50-vehicle", "S8c-v50-walker"])
        self.assertEqual(vs[3]["drive"]["speed_kmh"], 50)
        self.assertEqual(vs[3]["stimulus"]["target"], "walker")
        xml.dom.minidom.parseString(scenarios.xosc(vs[3]))
        with self.assertRaises(ValueError):
            scenarios.expand([{"id": "S9", "sweep": {"a.b": list(range(7)), "a.c": list(range(7)), "a.d": [1, 2]}}])


class V_VNext(unittest.TestCase):
    """v0.20 X-Verse vNext: portable paths, UC §11.7 checks and XDL export (xdl_bridge.py)."""
    UC = LIVE / "tests" / "fixtures" / "vnext" / "UC-902-cc-qnx.md"

    def test_V1_paths_follow_the_clone_and_the_environment(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "run_autoverse.py").write_text("")          # an autoverse checkout anywhere
            env = {**os.environ, "NIVI_AUTOVERSE": t, "XVERSE_WS": "/elsewhere/ws"}
            env.pop("NIVI_HOME", None)
            p = sh(sys.executable, "-c", "import nivi_paths as n; print(n.HOME, n.AUTOVERSE, n.VNEXT_WS)", env=env,
                   cwd=SCRIPTS)
            self.assertEqual(p.stdout.split(), [str(LIVE), t, "/elsewhere/ws"], p.stderr)
            # a configured path that is not an autoverse falls back to one found in the usual places (or stays)
            env["NIVI_AUTOVERSE"] = str(Path(t) / "nothing-here")
            p = sh(sys.executable, "-c", "import nivi_paths as n; print(n.is_autoverse(n.AUTOVERSE) or n.AUTOVERSE)",
                   env=env, cwd=SCRIPTS)
            self.assertIn(p.stdout.strip(), ("True", str(Path(t) / "nothing-here")), p.stderr)

    def test_V2_no_machine_path_in_factory_sources(self):
        """The factory must run from any clone: no path of this user's home (container paths such as /home/source
        are fine) and no /data workspace in scripts, roles, skills, agents, templates, harnesses."""
        bad = []
        for d in ("scripts", "roles", "skills", "claude", "templates", "harness", "knowledge"):
            for f in (LIVE / d).rglob("*"):
                if f.is_file() and f.suffix in (".py", ".sh", ".md", ".yaml") and "__pycache__" not in f.parts:
                    if re.search(re.escape(str(Path.home())) + r"/|/data/xverse", f.read_text(errors="replace")):
                        bad.append(str(f.relative_to(LIVE)))
        self.assertEqual(bad, [])

    def test_V3_section_11_7_rows_and_checks(self):
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools
        import xdl_bridge
        doc = uc_tools.parse(self.UC)
        rows = xdl_bridge.rows_117(doc)
        self.assertEqual((rows[0]["element"], rows[0]["target_class"], rows[0]["change"], rows[0]["deployment"]),
                         ("score", "virtual-machine", "new deployment", "local-autoverse-score-qnx"))
        if xdl_bridge.load_ref() is None:
            self.skipTest("reference XDL not available on this PC (xdl_bridge.py doctor)")
        self.assertEqual([r for r in xdl_bridge.uc_findings(doc) if r[0] == "error"], [])
        doc["tables"]["11.7"] = [(l, [c.replace("controller-target-output", "made-up").replace("virtual-machine", "vm")
                                      for c in r]) for l, r in doc["tables"]["11.7"]]
        rules = {r[1] for r in xdl_bridge.uc_findings(doc)}
        self.assertTrue({"CHK-30", "CHK-31"} <= rules, rules)

    def test_V4_scenario_and_deployment_export(self):
        sys.path.insert(0, str(SCRIPTS))
        import xdl_bridge
        if xdl_bridge.load_ref() is None:
            self.skipTest("reference XDL not available on this PC (xdl_bridge.py doctor)")
        sc, unmapped = xdl_bridge.scenario(str(self.UC), "local-autoverse-score-qnx")
        self.assertEqual([o["targetRef"]["element"] for o in sc["spec"]["observers"]],
                         ["cruise-target-flow", "vehicle-speed-flow"])
        self.assertEqual([u["criterion"] for u in unmapped], ["C-01-aeb"])
        self.assertTrue(all(t["relation"] == "verifies" for t in sc["metadata"]["traceability"]))
        dep = xdl_bridge.deployment(str(self.UC), "local-autoverse-score-qnx")
        b = next(b for b in dep["spec"]["bindings"] if b["logicalRef"]["element"] == "score")
        t = next(t for t in dep["spec"]["targets"] if t["id"] == b["targetId"])
        self.assertEqual((t["id"], t["targetClass"]), ("score-qnx-target", "virtual-machine"))
        art = next(a for a in dep["spec"]["artifacts"] if a["id"] in b["artifactIds"] and a.get("digest"))
        self.assertTrue(art["digest"].startswith("sha256:"))


class M_Modules(unittest.TestCase):
    """v0.20.5: module sources pinned by the repo, the B2 module check, static analysis on changed lines (offline)."""

    def git_repo(self, d, files):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", "-b", "main", d], check=True)
        for f, t in files.items():
            (Path(d) / f).parent.mkdir(parents=True, exist_ok=True)
            (Path(d) / f).write_text(t)
        subprocess.run(["git", "-C", d, "add", "-A"], check=True)
        subprocess.run(["git", "-C", d, "commit", "-q", "-m", "x"], check=True, env=env)
        return env

    MOD = ('bazel_dep(name = "score_communication", version = "0.3.0")\ngit_override(\n    module_name = '
           '"score_communication",\n    commit = "d609be928f146f96ef9d4f81abb4c06bc51f1135",\n    remote = '
           '"https://github.com/eclipse-score/communication.git",\n)\nbazel_dep(name = "score_baselibs", version = "0.2.13")\n')

    def test_M1_pins_and_module_use_come_from_the_repo(self):
        sys.path.insert(0, str(SCRIPTS))
        import module_src
        self.assertEqual(module_src.pins(self.MOD), {"score_communication": (
            "https://github.com/eclipse-score/communication.git", "d609be928f146f96ef9d4f81abb4c06bc51f1135")})
        with tempfile.TemporaryDirectory() as d:
            self.git_repo(d, {"cc_s-core/MODULE.bazel": self.MOD})
            self.assertIs(module_src.uses(d, "main", "SCORE-COM"), True)
            self.assertIs(module_src.uses(d, "main", "SCORE-LCM"), False)         # REQ-001: cc_s-core has no lifecycle
            self.assertIs(module_src.uses(d, "main", "SCORE-DIAG", ["external/OpenSOVD/"]), True)   # team marker
            self.assertIsNone(module_src.uses(d, "main", "SCORE-ORC"))            # no module mapped: not checked
            self.assertIsNone(module_src.uses(d, "main", "sw-app-adas"))

    def test_M2_brief_section_only_for_crews_and_registry_modules_have_no_folder(self):
        sys.path.insert(0, str(SCRIPTS))
        import module_src
        pb = load_phaseb()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "MODULE.bazel").write_text('bazel_dep(name = "score_baselibs", version = "0.2.13")\n')
            rs = module_src.refs(d, "SCORE-BASE")
            self.assertEqual([(x["module"], x["dir"]) for x in rs], [("score_baselibs", None)])
            self.assertIn("registry version", module_src.brief_lines(rs)[0])
        real = pb.module_refs
        pb.module_refs = lambda r, p: [{"module": "m", "commit": "a" * 40, "dir": "/x", "examples": ["/x/example"]}]
        try:
            self.assertEqual(pb.module_section(None, {}, "sw-architect"), [])
            sec = pb.module_section(None, {}, "builder")
            self.assertIn("`/x/example`", sec[0][1])
        finally:
            pb.module_refs = real

    def test_M3_static_analysis_counts_only_added_or_changed_lines(self):
        sys.path.insert(0, str(SCRIPTS))
        import harness
        with tempfile.TemporaryDirectory() as d:
            env = self.git_repo(d, {"a.sh": "echo 1\necho 2\necho 3\n"})
            base = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            (Path(d) / "a.sh").write_text("echo 1\necho TWO\necho 3\necho 4\n")
            (Path(d) / "b.sh").write_text("x\ny\n")
            subprocess.run(["git", "-C", d, "add", "-A"], check=True)
            subprocess.run(["git", "-C", d, "commit", "-q", "-m", "y"], check=True, env=env)
            self.assertEqual(harness.changed_lines(Path(d), base, ["a.sh", "b.sh"]), {"a.sh": {2, 4}, "b.sh": {1, 2}})


class Q_Quality(unittest.TestCase):
    """v0.20.6: coverage, mutation and MISRA evidence (the in-container parts tested offline)."""

    def test_Q1_mutants_only_in_code_never_in_strings_or_comments(self):
        sys.path.insert(0, str(SCRIPTS / "quality_in"))
        import mut
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "a.cpp"
            f.write_text('#include <x.h>\nif (a == b && ok) { x = y + 1; }\nlog("a == b");  // c > d\n'
                         'return speed > limit;\n')
            got = {(c["line"], c["old"].strip(), c["new"].strip()) for c in mut.candidates(str(f), [1, 2, 3, 4])}
            self.assertEqual(got, {(2, "==", "!="), (2, "&&", "||"), (2, "+", "-"), (4, ">", ">=")})

    def test_Q2_lcov_from_llvm_keeps_only_own_sources_and_merges_hits(self):
        sys.path.insert(0, str(SCRIPTS / "quality_in"))
        import cov
        files = {}
        lc = ("SF:/proc/self/cwd/score/cc/src/g.h\nDA:3,0\nDA:4,2\nBRDA:4,0,0,1\nBRDA:4,0,1,-\nend_of_record\n"
              "SF:/proc/self/cwd/external/score_baselibs+/x.h\nDA:1,5\nend_of_record\n")
        cov.parse_lcov(lc, ["score/cc/src/"], files)
        cov.parse_lcov("SF:/proc/self/cwd/score/cc/src/g.h\nDA:3,1\nBRDA:4,0,1,2\nend_of_record\n", ["score/cc/src/"], files)
        self.assertEqual(list(files), ["score/cc/src/g.h"])
        self.assertEqual(files["score/cc/src/g.h"]["lines"], {"3": 1, "4": 2})
        self.assertEqual(files["score/cc/src/g.h"]["branches"], {"4,0,0": True, "4,0,1": True})

    def test_Q3_scope_is_changed_production_cpp_not_tests(self):
        sys.path.insert(0, str(SCRIPTS))
        import quality
        with tempfile.TemporaryDirectory() as d:
            env = M_Modules.git_repo(self, d, {"ws/MODULE.bazel": "", "ws/app/BUILD": "", "ws/app/src/a.cpp": "int a;\n"})
            base = subprocess.run(["git", "-C", d, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            for f, t in {"ws/app/src/a.cpp": "int a = 1;\n", "ws/app/src/b.h": "int b;\n", "ws/app/tests/a_test.cpp": "x\n",
                         "ws/app/src/m_mock.h": "m\n", "ws/doc.md": "d\n"}.items():
                (Path(d) / f).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / f).write_text(t)
            subprocess.run(["git", "-C", d, "add", "-A"], check=True)
            subprocess.run(["git", "-C", d, "commit", "-q", "-m", "y"], check=True, env=env)
            h = {"check": {"src": "ws"}, "source_paths": ["ws/app/src/"], "test_paths": ["ws/app/tests/"]}
            src, prod, pats = quality.scope(Path(d), h, base)
            self.assertEqual((src, sorted(prod), pats), ("ws", ["ws/app/src/a.cpp", "ws/app/src/b.h"], ["//app/..."]))


class V2_Studio(unittest.TestCase):
    """v0.21: verification through Studio (studio_run.py analyze) and pointer-first ECU references."""

    def monitor(self, d, stall):
        rows, t0 = [], 1000.0
        for i in range(300):                                   # 30 s at 100 ms
            t = t0 + i * 0.1
            rows.append({"chg": {"t": t, "r": "outside", "k": "vehicle/status/clock_status", "v": str(2.0 + i * 0.1)}})
            v = str(40 + (i % 7))
            rows.append({"chg": {"t": t, "r": "outside", "k": "vehicle/status/velocity_status", "v": v}})
            rows.append({"chg": {"t": t + 0.012, "r": "vcu", "k": "vehicle/status/velocity_status", "v": v}})
            req = str(round(0.1 + (i % 9) * 0.05, 2))
            rows.append({"chg": {"t": t + 0.02, "r": "vcu", "k": "adas/cruise_control/thruttle_req", "v": req}})
            frozen = stall and 100 <= i < 120
            if not frozen:
                rows.append({"chg": {"t": t + 0.021, "r": "vcu", "k": "vcu/control/throttle_cmd", "v": req}})
            rows.append({"t": t, "lateMs": 0, "systemCpu": 40, "cpu": {}, "msgs": {"vcu": {
                "vehicle/command/acc_pedal_sts": 6, "vcu/control/throttle_cmd": 0 if frozen else 6}}})
        f = Path(d) / ("stall.jsonl" if stall else "ok.jsonl")
        f.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return f

    def test_V5_studio_analysis_passes_a_healthy_run_and_catches_a_vcu_stall(self):
        sys.path.insert(0, str(SCRIPTS))
        import studio_run
        with tempfile.TemporaryDirectory() as d:
            ok = studio_run.analyze(self.monitor(d, False))
            bad = studio_run.analyze(self.monitor(d, True))
        self.assertEqual(ok["verdicts"]["simSpeedMin"], "PASS")
        self.assertEqual(ok["verdicts"]["vcuFreezes"], "PASS")
        self.assertLessEqual(ok["metrics"]["bridgeToVcuP95Ms"], 20)
        self.assertEqual(bad["verdicts"]["vcuFreezes"], "FAIL")
        self.assertGreaterEqual(bad["metrics"]["vcuFreezeLongestS"], 1.5)

    def test_V6_ecu_references_reach_only_the_crew_roles(self):
        pb = load_phaseb()
        real, real_home = pb.CFG, pb.HOME
        tmp = tempfile.TemporaryDirectory()
        (Path(tmp.name) / "vecu").mkdir()
        pb.HOME = Path(tmp.name)                            # a throwaway factory: no dependency on this machine
        pb.CFG = {**real, "liverun": {"ecu_runtime": {"x": {"references": [{"path": "vecu", "what": "working code"}],
                                                             "gotchas": ["trap (solved in a.sh)"]}}}}
        try:
            builder = pb.reference_section(["x"], "builder")
            self.assertTrue(builder and "trap (solved in a.sh)" in builder[0][1])
            self.assertEqual(pb.reference_section(["x"], "trs-writer"), [])
            self.assertEqual(pb.reference_section(["y"], "builder"), [])
        finally:
            pb.CFG, pb.HOME = real, real_home
            tmp.cleanup()


class W3_SelfLearning(unittest.TestCase):
    """v0.22: machine paths for harness mounts, the Studio gate, the harvest boundary and the learnt catalogue."""

    def test_W3_harness_mounts_come_from_machine_paths_and_fail_loudly(self):
        sys.path.insert(0, str(SCRIPTS))
        import harness, nivi_paths
        real = nivi_paths.merged
        with tempfile.TemporaryDirectory() as d:
            nivi_paths.merged = lambda section: {"qnx_sdp": d} if section == "machine" else real(section)
            try:
                args = harness.run_extras({"run": {"mounts": ["${QNX_SDP}:/opt/qnx:ro"]}})
                self.assertEqual([x for i, x in enumerate(args) if not (x == "--cpus" or (i and args[i - 1] == "--cpus"))],
                                 ["-v", f"{d}:/opt/qnx:ro"])   # v0.23.20: a --cpus share may come first
                with self.assertRaises(SystemExit):
                    harness.run_extras({"run": {"mounts": ["${QNX_MISSING}:/x"]}})
                self.assertEqual([x for x in harness.run_extras({}) if x != "--cpus" and not x.isdigit()], [])   # only the CPU share
            finally:
                nivi_paths.merged = real

    def test_W4_studio_gate_asks_before_taking_the_desktop(self):
        pb = load_phaseb()
        real_s, real_b = pb.settings_of, pb.studio_busy

        class R:
            req, st = "REQ-T", {"decisions": {}}

            def decision(self, node):
                return self.st["decisions"].pop(node, None)
        r = R()
        try:
            pb.studio_busy = lambda: ""
            pb.settings_of = lambda req: {"studio_runs": "ask"}
            with self.assertRaises(pb.Human):
                pb.studio_gate(r, [{"test": "T-1", "studio": True}])
            r.st["decisions"]["B13-studio"] = pb.STUDIO_RUN_NOW
            pb.studio_gate(r, [{"test": "T-1", "studio": True}])          # confirmed: no stop
            pb.studio_busy = lambda: "port 8881 is in use"
            pb.settings_of = lambda req: {"studio_runs": "auto"}
            with self.assertRaises(pb.Human):                              # busy always stops
                pb.studio_gate(r, [{"test": "T-1", "studio": True}])
            pb.studio_gate(r, [])                                          # no Studio rows: nothing to ask
        finally:
            pb.settings_of, pb.studio_busy = real_s, real_b

    def test_W5_harvest_writes_only_knowledge_and_catalogue_merges_on_load(self):
        sys.path.insert(0, str(SCRIPTS))
        import harvest, nivi_paths
        with self.assertRaises(SystemExit):
            harvest.safe_target("scripts/phaseb.py")
        self.assertTrue(str(harvest.safe_target("knowledge/platforms/x/traps.md")).endswith("knowledge/platforms/x/traps.md"))
        real = nivi_paths.HOME
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "config.yaml").write_text("liverun:\n  ecu_runtime:\n    a: {stack: old}\n")
            (Path(d) / "knowledge" / "catalogue").mkdir(parents=True)
            (Path(d) / "knowledge" / "catalogue" / "a.yaml").write_text("status: obsolete\nreplaced_by: b\n")
            (Path(d) / "knowledge" / "catalogue" / "b.yaml").write_text("stack: new\n")
            nivi_paths.HOME = Path(d)
            try:
                rt = nivi_paths.config()["liverun"]["ecu_runtime"]
            finally:
                nivi_paths.HOME = real
        self.assertEqual(rt["a"], {"stack": "old", "status": "obsolete", "replaced_by": "b"})
        self.assertEqual(rt["b"], {"stack": "new"})


class Z_Twin(unittest.TestCase):
    def test_Z1_twin_plan_is_isolated_from_the_live_stack(self):
        h = Home()
        try:
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t"}
            repo = h.d / "tryout/feat/bridges/someip"
            (repo / "zenoh-someip-bridge/config").mkdir(parents=True)
            (repo / "zenoh-someip-bridge/config/vsomeip.gateway.json").write_text('{"unicast": "172.31.42.2"}')
            (repo / "zenoh-someip-bridge/CMakeLists.txt").write_text("project(x)\n")
            sh("git", "init", "-q", "-b", "nivi/feat", repo, env=env)
            sh("git", "-C", repo, "add", "-A", env=env)
            sh("git", "-C", repo, "commit", "-qm", "init", env=env)
            (repo / "zenoh-someip-bridge/UNCOMMITTED").write_text("x")      # never in the snapshot
            p = sh(sys.executable, h.d / "scripts/xvtwin.py", "plan", "REQ-T", env=h.env)
            self.assertEqual(p.returncode, 0, p.stderr)
            tdir = h.d / "tryout/feat/twin"
            comp = (tdir / "compose.yaml").read_text()
            self.assertIn("name: xvb-feat", comp)
            self.assertNotIn("172.31.42.", comp)
            self.assertNotIn("network_mode", comp)
            self.assertIn("127.0.0.1:17447:7447", comp)
            self.assertIn('$$SD_MULTICAST', comp, "compose must not expand the container's variables")
            snap = tdir / "src/bridge-e2e"
            self.assertIn("172.31.142.2", (snap / "config/vsomeip.gateway.json").read_text())
            self.assertFalse((snap / "UNCOMMITTED").exists(), "the twin is a snapshot of committed code only")
            self.assertIn("172.31.42.2", (repo / "zenoh-someip-bridge/config/vsomeip.gateway.json").read_text(),
                          "the clone itself is never rewritten")
            self.assertNotIn("score-adas", comp, "optional services only with --with")
        finally:
            h.close()

    def test_Z3_existing_first_no_copy_of_an_existing_ecu_without_a_reason(self):
        """v0.19.5 PO rule: tests run on the existing vECUs; the twin copies an existing ECU only with a recorded reason."""
        tw = (SCRIPTS / "xvtwin.py").read_text()
        body = tw[tw.index("def up("):tw.index("    if pi_reachable():")]
        self.assertIn("existing_vecus(with_)", body)
        self.assertIn("if have and (not reason or not po or re.search(r\"autonomous\", po, re.I))", body)
        self.assertNotIn('get("allowed")', SRC)
        self.assertIn('(CFG.get("liverun") or {}).get("bench_services")', tw, "the live ECU map lives under liverun:")
        cfg = yaml.safe_load((LIVE / "config.yaml").read_text())
        self.assertTrue(set(cfg["twin"]["services"]) & set(cfg["liverun"]["bench_services"]),
                        "every twin service must be checkable against an existing live ECU")

    def test_Z2_xv_compose_twin_mode_refusals(self):
        xc = SCRIPTS / "xv-compose"
        p = sh(sys.executable, xc, "ps", env={**os.environ, "XV_TWIN_PROJECT": "docker_setup", "XV_TWIN_COMPOSE": "/x"})
        self.assertEqual(p.returncode, 4)
        with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
            p = sh(sys.executable, xc, "build", env={**os.environ, "XV_TWIN_PROJECT": "xvb-t", "XV_TWIN_COMPOSE": f.name})
            self.assertEqual(p.returncode, 4)


# ───────────────────────────── P: recorded evidence of real runs

class G_Grant(unittest.TestCase):
    def test_G1_a_path_grant_buys_one_more_code_review(self):
        """REQ-001 regression: after the PO granted paths at review round 3, the new code went straight to
        'REJECT after N rounds' without being reviewed."""
        body = SRC[SRC.rindex('d.startswith("Add these paths")'):][:400]     # the builder's grant (last one)
        self.assertIn('ps["review_bonus"]', body)
        self.assertIn('LIM.get("review_rounds", 3) + ps.get("review_bonus", 0)', SRC)


class I_Integration(unittest.TestCase):
    def test_I1_b11_uses_one_integrate_call(self):
        """v0.19.3: B11 does not rebuild a mount-mode harness (S-CORE/Bazel) from scratch: one `harness.py integrate`."""
        body = SRC[SRC.index("def step_integration") if "def step_integration" in SRC else 0:]
        self.assertIn('"harness.py"), "integrate"', SRC)
        self.assertNotIn('"harness.py"), "build", "--feature", r.feature, "--clone", str(c), "--harness", str(h),\n                 "--tag", tag', SRC)

    def test_I2_integrate_gates_on_the_incremental_check_first(self):
        h = (SCRIPTS / "harness.py").read_text()
        body = h[h.index("def integrate("):h.index("FAIL_LINE = re.compile(")]
        self.assertLess(body.index("mount_check("), body.index('"docker", "tag", img, target'))
        self.assertNotIn('"docker", "commit"', body, "rule 3c: the bench reuses base image + cache volume, no copy")
        self.assertIn('"mode") != "mount"', body)


class J_B13Reuse(unittest.TestCase):
    def test_J1_b13_takes_b11_verdicts_for_the_same_test_cases(self):
        pb = load_phaseb()
        h = Home()
        try:
            j = h.ws / "20-ecu-integration/runs/R1/results"
            j.mkdir(parents=True)
            (j / "junit.xml").write_text('<testsuite><testcase name="ITC10_case_ok"/><testcase name="ITC10_case_bad">'
                                         '<failure message="x"/></testcase></testsuite>')
            sd = h.ws / "sys"
            sd.mkdir()
            (sd / "a.sh").write_text('replay_case "ITC10_case_ok"')
            (sd / "b.sh").write_text('replay_case "ITC10_case_bad"')
            (sd / "c.sh").write_text('echo something else')
            class R:            # the part of Run that b11_reuse reads
                ws = h.ws
                st = {"runs": {"integration": [{"run": "R1", "pass": True, "repo": "x", "sha": "abc"}]}}
            pb.rc_shas = lambda r: {"x": "abc"}      # v0.27.1 (audit #8): only an integration of the current HEAD
            out = pb.b11_reuse(R, sd, [{"test": "A", "script": "a.sh"}, {"test": "B", "script": "b.sh"},
                                        {"test": "C", "script": "c.sh"}])
            self.assertEqual({k: v[0] for k, v in out.items()}, {"A": True, "B": False})
        finally:
            h.close()


class H_H2Gate(unittest.TestCase):
    def test_H1_no_h2_without_live_evidence(self):
        """v0.19.8 PO rule: H2 says up front when live evidence is missing; the policy never approves it then."""
        pb = load_phaseb()
        class R:
            st = {"runtime": {"status": "not run (PO decision)", "rows": ["SYS-T-08"]}, "runs": {}}
        head, gaps = pb.live_evidence(R)
        self.assertTrue(head.startswith("LIVE EVIDENCE: NONE"))
        self.assertTrue(gaps)
        body = SRC[SRC.index("def h2_blockers"):SRC.index("def auto_choice")]
        self.assertIn("live_evidence(r)[1]", body)
        ac = SRC[SRC.index("def auto_choice"):SRC.index("# ───────────────────────────── v0.19: pinned")]
        self.assertNotIn('startswith("Skip")), None)      # never run CARLA', ac)
        self.assertIn("head, gaps = live_evidence(r)", SRC[SRC.index("def step_h2"):])


class D_RcDeploy(unittest.TestCase):
    def test_D1_applied_stack_parses_the_undo_chain_newest_first(self):
        import importlib.util
        h = Home()
        try:
            (h.d / "patches/feat").mkdir(parents=True)
            (h.d / "patches/feat/APPLIED").write_text(
                "2026-01-01T00:00:00 applied /x/old to /a; undo: /x/old/deploy.sh undo\n"
                "2026-01-02T00:00:00 undo of feat delivery: all patches reverse-applied\n"
                "2026-01-03T00:00:00 applied /x/d1 to /a (12 patches); undo: /x/d1/deploy.sh undo\n"
                "2026-01-04T00:00:00 + delta applied on top; undo: /x/d2/rollback.sh (before d1)\n"
                "2026-01-04T00:00:01 applied release candidate /x/d1 (rc-deploy); undo: /x/d1/deploy.sh undo\n")
            os.environ["NIVI_HOME"] = str(h.d)
            spec = importlib.util.spec_from_file_location("rcd", SCRIPTS / "rcdeploy.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            self.assertEqual([x["undo"] for x in m.applied_stack("feat")], ["/x/d2/rollback.sh", "/x/d1/deploy.sh undo"])
        finally:
            os.environ.pop("NIVI_HOME", None)
            h.close()

    def test_D2_b14_deploys_the_release_candidate_and_never_by_policy(self):
        self.assertIn('"B14-deploy")', SRC[SRC.index("NEVER_AUTO ="):][:200])
        body = SRC[SRC.index("def step_runtime"):]
        self.assertLess(body.index("rc_deploy(r)"), body.index('_liverun(r, "drive"'))
        rd = (SCRIPTS / "rcdeploy.py").read_text()
        self.assertIn('re.search(r"autonomous", by, re.I)', rd)
        self.assertIn("supervised and re.search", rd, "never restart a container run_autoverse.py supervises")

    def test_D3_outside_repo_skipped_and_installed_rc_detected(self):
        """An app outside ~/autoverse (cluster APK) is left out of deploy.sh (--skip) and is at the release candidate
        when APPLIED records an install of the tested tip."""
        import importlib.util
        h = Home()
        try:
            (h.d / "patches/feat").mkdir(parents=True)
            (h.d / "patches/feat/APPLIED").write_text(
                "2026-01-01T00:00:00 + cluster APK (nivi/feat 21c5baf) installed on cuttlefish; undo: adb install x\n")
            os.environ["NIVI_HOME"] = str(h.d)
            spec = importlib.util.spec_from_file_location("rcd3", SCRIPTS / "rcdeploy.py")
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            self.assertTrue(m.installed_at("feat", "21c5baf01ff5"))
            self.assertIsNone(m.installed_at("feat", "aaaaaaa0000"))
        finally:
            os.environ.pop("NIVI_HOME", None)
            h.close()
        t = (SCRIPTS.parent / "templates/delivery/deploy.sh").read_text()
        self.assertIn("--skip) SKIP+=", t)
        with tempfile.TemporaryDirectory() as d:
            lst = Path(d) / "l"
            lst.write_text("android/app\ta\tp1\nvecu/x\tx\tp2\n")
            out = subprocess.run(["bash", "-c", "printf '%s\\n' android/app | awk -F'\\t' 'NR==FNR {s[$1]=1; next} "
                                  "!($1 in s)' - " + str(lst)], capture_output=True, text=True).stdout
            self.assertEqual(out.split(), ["vecu/x", "x", "p2"])

    def test_D4_deployed_code_is_built_before_the_release_candidate(self):
        """v0.19.10 (REQ-001 aeb_probe): B11 builds every owned Bazel package, every check builds the Bazel packages of
        its source paths, and a path grant extends the package harness."""
        import importlib.util
        pb = load_phaseb()
        spec = importlib.util.spec_from_file_location("hz", SCRIPTS / "harness.py")
        hz = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hz)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for x in ("src/a/probe", "src/a/conf", "src/b"):
                (d / x).mkdir(parents=True)
            (d / "src/a/probe/BUILD.bazel").write_text("")
            (d / "src/b/BUILD").write_text("")
            hy = {"check": {"src": "src", "build": "bazel build //x"}, "source_paths": ["src/a/probe/", "src/a/conf/"]}
            pk = [{"owned_paths": ["src/a/probe/", "src/a/conf/", "src/b/", "src/b/x.json"]}]
            self.assertEqual(pb.owned_bazel_targets(d, hy, pk), ["//a/probe/...", "//b/..."])
            self.assertEqual(hz.src_targets(d, hy), ["//a/probe/..."])
            self.assertEqual(pb.owned_bazel_targets(d, {"check": {"build": "make"}}, pk), [])
            (d / "h.yaml").write_text("repo: r\nsource_paths:\n  - src/a/conf/\ntest:\n  cmd: x\n")
            class R:
                ws = d
                def log(self, x): pass
            pb.grant_harness_paths(R(), {"key": "k", "harness": "h.yaml"}, ["src/a/probe/", "src/a/conf/"])
            import yaml
            self.assertEqual(yaml.safe_load((d / "h.yaml").read_text())["source_paths"], ["src/a/conf/", "src/a/probe/"])
        self.assertIn("grant_harness_paths(r, p, paths)", SRC)
        self.assertIn('"--also"', SRC[SRC.index("also = owned_bazel_targets"):][:600])

    def test_D5_cost_and_value_per_step(self):
        """v0.19.11 (PO improvement 5): stepcost.py splits LLM sessions, tokens, USD, time and found/passed per step."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("stc", SCRIPTS / "stepcost.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        with tempfile.TemporaryDirectory() as d:
            ws = Path(d)
            (ws / ".phaseb/logs").mkdir(parents=True)
            (ws / ".phaseb/logs/001-builder.out.json").write_text(json.dumps(
                {"usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5},
                 "total_cost_usd": 1.5, "duration_ms": 60000}))
            (ws / ".phaseb/events.log").write_text(
                "2026-01-01T00:00:00+00:00 == B5-crews\n"
                "2026-01-01T00:00:01+00:00 LLM 001 builder (sonnet) pkg/A attempt 1\n"
                "2026-01-01T00:10:00+00:00 LLM 001 builder -> done: x\n"
                "2026-01-01T00:10:01+00:00 C3 pkg/A: code review REJECT\n"
                "2026-01-01T00:20:00+00:00 == B11-integration\n"
                "2026-01-01T00:30:00+00:00 B11 integration r 1: PASS\n")
            rows = {x["step"]: x for x in m.collect(ws)}
        self.assertEqual(rows["B5-crews"]["sessions"], 1)
        self.assertEqual(rows["B5-crews"]["context"], 100)
        self.assertEqual(rows["B5-crews"]["found"], 1)
        self.assertEqual(rows["B5-crews"]["wall_s"], 1200)
        self.assertEqual(rows["B11-integration"]["passed"], 1)
        self.assertIn('"stepcost.py"', SRC)

    def test_D6_uc_budget_gate(self):
        """v0.19.11 (PO improvement 4): uc_tools.py budget exits 1 over budget; A7 slims once; H1 records over-budget."""
        ut = (SCRIPTS / "uc_tools.py").read_text()
        self.assertIn('"budget"]', ut)
        self.assertIn("sys.exit(1 if over else 0)", ut)
        an = (SCRIPTS.parent / "claude/commands/nivi-analyze.md").read_text()
        self.assertIn("uc_tools.py budget", an)
        self.assertIn("never drop a", an)
        nv = (SCRIPTS.parent / "claude/commands/nivi.md").read_text()
        self.assertIn("over budget (recorded)", nv)
        self.assertIn("`uc_tools.py budget` exits 0", nv)

    def test_D7_reopened_branch_synced_and_review_diff_is_the_package_only(self):
        """v0.19.11 (REQ-001 PR-004): a reopened package branch gets nivi/<feature> merged in; the review diff starts at
        the merge-base with nivi/<feature>, so other teams' integrated work is never shown as reverted."""
        pb = load_phaseb()
        with tempfile.TemporaryDirectory() as d:
            c = Path(d)
            g = lambda *a: subprocess.run(["git", "-C", str(c), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                          capture_output=True, text=True, check=True).stdout.strip()
            g("init", "-q", "-b", "nivi/f")
            (c / "a").write_text("1\n"); g("add", "a"); g("commit", "-qm", "base")
            g("checkout", "-qb", "pkg"); (c / "p").write_text("p\n"); g("add", "p"); g("commit", "-qm", "pkg")
            g("checkout", "-q", "nivi/f"); g("merge", "-q", "--no-ff", "-m", "int pkg", "pkg")
            (c / "o").write_text("other team\n"); g("add", "o"); g("commit", "-qm", "other team")
            base = g("rev-parse", "HEAD")                       # the newer baseline (as in REQ-001)
            g("checkout", "-q", "pkg"); (c / "p").write_text("fix\n"); g("commit", "-qam", "fix")
            self.assertIn("o", g("diff", "--name-only", f"{base}..HEAD").split())   # the old, misleading diff
            class R:
                feature, req = "f", "REQ-T"
                def log(self, x): pass
            pb.sync_branch(R(), c, "pkg", "pkg")
            self.assertEqual(subprocess.run(["git", "-C", str(c), "merge-base", "--is-ancestor", "nivi/f", "pkg"]).returncode, 0)
            rb = pb.review_base(c, base, "nivi/f")
            self.assertEqual(g("diff", "--name-only", f"{rb}..HEAD").split(), ["p"])
            # the scope check after a sync starts at the sync point, not at the older tests commit
            tc = g("rev-parse", "pkg~2")
            sb = pb.scope_base(c, tc, "nivi/f")
            self.assertNotIn("o", g("diff", "--name-only", f"{sb}..HEAD").split())
        self.assertIn("sync_branch(r, c, k, branch)", SRC)

    def test_D8_early_integration_per_repo(self):
        """v0.19.11 (PO improvement 2): a repo whose packages are all done integrates during B5; B11 reuses the run of
        the same commit; an early FAIL of one package of that repo restarts its crew at once."""
        self.assertIn("ei.submit(early_integration, r, p[\"key\"])", SRC)
        body = SRC[SRC.index("def integrate_repo"):SRC.index("def step_integration")]
        self.assertIn('done.get("sha") == sha', body)
        self.assertIn("futs[ex.submit(crew, r, q)] = q", SRC)

    def test_D9_board_shows_why_a_team_went_back(self):
        """v0.19.12 (PO): the team flow lists every return (when, from -> to, who, why, file) from events.log."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("brd", SCRIPTS / "nivi-board.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        k = "ecu/plat/comm/TEAM"
        ev = [f"2026-01-01T00:00:00+00:00 LLM 007 code-reviewer (opus) {k} attempt 1",
              "2026-01-01T00:01:00+00:00 LLM 007 code-reviewer -> REJECT [3 turns]: probe leaks",
              f"2026-01-01T00:02:00+00:00 C4 {k}: attempt failed -> next tier opus: harness check failed: x",
              f"2026-01-01T00:03:00+00:00 REOPEN {k}: back to build: /w/problems/PR-9.md",
              f"2026-01-01T00:04:00+00:00 LLM 008 builder (opus) other/pkg attempt 1"]
        with tempfile.TemporaryDirectory() as d:
            out = m.returns_of(ev, k, d)
        self.assertEqual([(x["from"], x["to"]) for x in out], [("review", "code"), ("code", "code"), ("done", "code")])
        self.assertIn("probe leaks", out[0]["why"])
        self.assertIn("harness check failed", out[1]["why"])
        self.assertEqual(out[2]["file"], "/w/problems/PR-9.md")
        self.assertIn("Why it went back", (SCRIPTS / "nivi-board.py").read_text())
        self.assertIn('r.log(f"REOPEN {a.package}', SRC)

    def test_D10_drive_preflight_checks_the_deployed_release_candidate(self):
        """v0.19.14: after an rcdeploy, the drive preflight checks the RC (rcdeploy plan), not an older delivery in
        live-run.yaml; deploy.sh status does not call a repo outside ~/autoverse 'changed'."""
        lv = (SCRIPTS / "liverun.py").read_text()
        self.assertIn('"deployed-rc.json"', lv[lv.index("def cmd_preflight"):])
        self.assertIn("deployed outside it", (SCRIPTS.parent / "templates/delivery/deploy.sh").read_text())

    def test_D11_ecu_health_gate_and_progress(self):
        """v0.19.15 (PO, PR-005): an ECU process that died (argv0, not an argument) or a crash line stops the drive or
        voids it (no routing); long B14 steps write PROGRESS lines."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("lvr", SCRIPTS / "liverun.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        ps = ("/home/source/bazel-bin/score/aeb/aeb_main --service_instance_manifest x\n"
              "/home/source/bazel-bin/tests/integration/someipd/someipd.exe --configuration /tmp/gatewayd_config.bin\n")
        calls = []
        def fake_sh(*cmd, timeout=20):
            calls.append(cmd)
            out = {"inspect": "true 2026-11-10T16:06:07.123456Z", "exec": ps}.get(cmd[1], "")
            if cmd[0] == "sh":
                out = "entrypoint.sh: line 206: 34 Segmentation fault (core dumped) gatewayd"
            return subprocess.CompletedProcess(cmd, 0, out, "")
        m.sh = fake_sh
        m.factory_cfg = lambda: {"ecu_runtime": {"e": {"health": {"container": "c", "processes": ["aeb_main", "gatewayd", "someipd"]}}}}
        rows = m.ecu_health(min_up=0)
        self.assertIn("NOT RUNNING: gatewayd", rows[0][2])
        self.assertFalse(rows[1][0])
        self.assertIn('ecu_health_gate(r, "before the drive")', SRC)
        self.assertIn('ecu_health_gate(r, "after the drive"', SRC)
        g = SRC.index('ecu_health_gate(r, "after the drive"')
        self.assertLess(g, SRC.index("_live_ecu_bench(r)", g))          # the gate comes before the bench + routing
        self.assertLess(SRC.index("_live_ecu_bench(r)", g), SRC.index("route_ecu_bench(r, eb)", g))
        self.assertIn('with heartbeat(r, "B14 drive', SRC)
        self.assertIn('"B14-health"', SRC[SRC.index("NEVER_AUTO ="):][:120])

    def test_D12_known_gaps_are_not_routed(self):
        """v0.19.16 (PO, PR-006): tests the PO accepted as known gaps are skipped by the ECU-bench routing and listed in
        the H2 evidence; the autonomous policy cannot accept one."""
        pb = load_phaseb()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "30-system-verification").mkdir()
            (Path(d) / "30-system-verification/known-gaps.yaml").write_text("- {test: T1, pr: PR-9, by: PO, why: x}\n")
            self.assertIn("T1", pb.known_gaps(d))
        body = SRC[SRC.index("def route_ecu_bench"):]
        self.assertLess(body.index("if name in kg:"), body.index('if v == "FAIL"'))
        self.assertIn("## Known gaps accepted by the PO", SRC)
        self.assertIn("accepting a known gap is the PO's decision", SRC)

    def test_D13_ecu_bench_no_test_change_goes_to_builder(self):
        """v0.19.17 (REQ-001 visits 173-175): a live-only ECU-bench failure the test writer keeps ("right test, wrong
        behaviour") goes to the builder, not back to the test writer; and 'waiting for your restart' is not a failure."""
        body = SRC[SRC.index("changed = changed_files(c, \"HEAD\")"):]
        i = body.index('ps.get("cr") == "ECU-BENCH"')
        self.assertLess(i, body.index('"no test files changed"'))
        self.assertIn('"cr_feedback": str(fb)', SRC)
        rc = (PHASEB.parent / "rcdeploy.py").read_text()
        self.assertIn("WAITING FOR YOUR RESTART", rc)

    def test_D14_old_names_still_parse(self):
        """v0.19.23: older documents still parse. On a SWR the old SIT / Sub-ART is the Responsible team; on a SYS the
        old IT / SIT / ITD / Teams touched rows only give warning CLS-14."""
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools as u
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "TRS-x.md"
            f.write_text("# TRS\n\n## 5. Derived\n\n#### SWR-01 — t\n| Attribute | Value |\n|---|---|\n| ECU | `score-adas` |\n"
                         "| ART | sw-xverse-platform |\n| Sub-ART | SCORE-COM |\n| Component | c |\n| Type | functional |\n"
                         "| ASIL / cyber | QM / not CS-relevant |\n| Parent | SYS-01 |\n| Interface | — |\n"
                         "| Verification | v · T · SWE.4 |\n| Status | draft |\n\n**Requirement:** The ECU shall do X within 10 ms.\n")
            b = [x for x in u.parse(str(f))["blocks"] if x["id"] == "SWR-01"][0]
            self.assertEqual(b["attrs"]["Team"], "SCORE-COM")
            self.assertEqual(u.layer_of(b["attrs"]["Team"]), "Platform")
            self.assertEqual(u.layer_of("sw-app-adas"), "Application")

    def test_D15_sys_ecu_only_swr_component_and_team(self):
        """v0.19.23 (PO, 2026-11-10): a SYS carries only its ECU; a SWR carries ECU, Component and one Responsible team
        (BLK-02 if missing, CLS-11 for NA, CLS-03 unknown); old classification rows are warning CLS-14."""
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools as u
        doc = u.parse(str(LIVE / "tests/fixtures/UC-900-sample.md"))
        self.assertNotIn("Team", u.REQUIRED["SYS"])
        self.assertTrue({"ECU", "Component", "Team"} <= set(u.REQUIRED["SWR"]))
        sysa = {"ECU": "vehicle-ecu", "Function": "F-01", "Type": "functional", "ASIL / cyber": "QM / not CS-relevant",
                "Source": "STK-01", "Verification": "test", "Release": "R1", "Status": "draft"}
        swra = {"ECU": "vehicle-ecu", "Component": "KVS", "Type": "functional", "ASIL / cyber": "QM / not CS-relevant",
                "Parent": "SYS-01", "Interface": "—", "Verification": "test", "Status": "draft"}

        def probs(kind, attrs):
            b = {"id": f"{kind}-01", "kind": kind, "attrs": attrs, "problems": [], "title": "t", "line": 1,
                 "requirement": "The ECU shall do X within 10 ms.", "rationale": "r", "section": "7", "subsection": None}
            return {(x[0], x[1]) for x in u.lint_block(b, doc) if x[1].startswith(("CLS", "BLK-02"))}
        self.assertEqual(probs("SYS", sysa), set())
        self.assertEqual(probs("SYS", dict(sysa, ART="sw-xverse-app", **{"Sub-ART": "sw-app-adas"})), {("warning", "CLS-14")})
        self.assertEqual(probs("SWR", dict(swra, Team="SCORE-PER")), set())
        self.assertEqual(probs("SWR", dict(swra, Team="sw-app-vehicle-motion")), set())
        self.assertEqual(probs("SWR", dict(swra, Team="NA")), {("error", "CLS-11")})
        self.assertEqual(probs("SWR", dict(swra, Team="SCORE-FOO")), {("error", "CLS-03")})
        self.assertIn(("error", "BLK-02"), probs("SWR", swra))
        self.assertEqual(probs("SWR", dict(swra, Team="SCORE-PER", ART="sw-xverse-platform")), {("warning", "CLS-14")})

    def test_D16_one_ecu_per_requirement(self):
        """v0.19.20: exactly one ECU per requirement (CLS-13), SYS and SWR."""
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools as u
        doc = u.parse(str(LIVE / "tests/fixtures/UC-900-sample.md"))
        for kind, ecu, bad in [("SYS", "score-adas", False), ("SYS", "score-adas, vcu", True),
                               ("SWR", "score-adas + vcu", True), ("SWR", "score-adas", False)]:
            b = {"id": f"{kind}-01", "kind": kind, "attrs": {"ECU": ecu, "Team": "sw-app-adas"}, "problems": [],
                 "title": "t", "line": 1, "requirement": "r", "rationale": "r", "section": "7", "subsection": None}
            self.assertEqual(any(x[1] == "CLS-13" for x in u.lint_block(b, doc)), bad, (kind, ecu))

    def test_D17_architect_allocates_sys_to_teams_of_the_stack(self):
        """v0.19.23: Phase B seeds one package per ECU × team of the ECU's stack (UC §11.3) with every SYS under
        `unallocated`; the B2 check wants every SYS allocated, allows one SYS in several packages, rejects a team that
        is not on the ECU's stack and a package without SYS."""
        sys.path.insert(0, str(SCRIPTS))
        import types
        import phaseb as pb
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            uc = d / "UC-900-sample.md"
            uc.write_text((LIVE / "tests/fixtures/UC-900-sample.md").read_text() +
                          "\n## 11. System architecture\n\n### 11.3 Software stack per ECU\n"
                          "| ECU | Layer | Technology | Responsible team |\n|---|---|---|---|\n"
                          "| `aeb-ecu` | Application | app | sw-app-adas |\n| | Middleware | mw::com | SCORE-COM |\n")
            r = types.SimpleNamespace(ws=d / "ws", uc_file=uc, req="REQ-NONE")
            pb.seed_packages(r)
            pk = pb.packages(r)
            self.assertEqual(sorted(p["key"] for p in pk["packages"]), ["aeb-ecu/SCORE-COM", "aeb-ecu/sw-app-adas"])
            self.assertEqual({p["layer"] for p in pk["packages"]}, {"Application", "Platform"})
            self.assertIn("SYS-01", pk["unallocated"]["aeb-ecu"])
            errs = " | ".join(pb.check_packages(r))
            self.assertIn("SYS-01 of the UC is not allocated", errs)
            self.assertIn("no SYS allocated", errs)
            # the architect allocates SYS-01 to both teams, SYS-02 (ECU cluster) to an unknown-on-stack team
            for p in pk["packages"]:
                p["sys"] = ["SYS-01"]
            pk["packages"].append({"key": "aeb-ecu/SCORE-PER", "ecu": "aeb-ecu", "team": "SCORE-PER", "sys": ["SYS-02"]})
            del pk["unallocated"]
            (r.ws / "10-teams/packages.yaml").write_text(yaml.safe_dump(pk))
            errs = " | ".join(pb.check_packages(r))
            self.assertNotIn("allocated to two packages", errs)
            self.assertNotIn("not allocated", errs)
            self.assertIn("aeb-ecu/SCORE-PER: team SCORE-PER is not on the stack of ECU aeb-ecu", errs)
            self.assertEqual(pb.key_team("aeb-ecu/SCORE-COM"), "SCORE-COM")
            self.assertEqual(pb.key_team("score-adas/sw-xverse-app/sw-app-adas/NA"), "sw-app-adas")

    def test_D18_teams_ap_sim_aaos_planned_legacy(self):
        """v0.19.24 (PO, 2026-11-10): AUTOSAR Adaptive teams AP-*, XV-SIM and XV-AAOS are platform teams; XV-OTA /
        XV-SAFETY / AP-PER / AP-DIAG / AP-TIME are planned (warning CLS-15); XV-ADAPTIVE is legacy (warning CLS-16)."""
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools as u
        doc = u.parse(str(LIVE / "tests/fixtures/UC-900-sample.md"))
        for t in ("AP-COM", "AP-LCM", "AP-LOG", "AP-SEC", "AP-UCM", "AP-BASE", "AP-INT", "XV-SIM", "XV-AAOS"):
            self.assertIn(t, u.TEAMS)
            self.assertEqual(u.layer_of(t), "Platform")
        self.assertNotIn("XV-ADAPTIVE", u.TEAMS)

        def probs(team):
            b = {"id": "SWR-01", "kind": "SWR", "attrs": {"ECU": "radar-ecu", "Team": team}, "problems": [], "title": "t",
                 "line": 1, "requirement": "r", "rationale": "r", "section": "5", "subsection": None}
            return {(x[0], x[1]) for x in u.lint_block(b, doc) if x[1] in ("CLS-03", "CLS-15", "CLS-16")}
        self.assertEqual(probs("AP-COM"), set())
        self.assertEqual(probs("XV-OTA"), {("warning", "CLS-15")})
        self.assertEqual(probs("XV-ADAPTIVE"), {("warning", "CLS-16")})
        self.assertEqual(probs("AP-FOO"), {("error", "CLS-03")})
        d2 = {"tables": {"11.3": [(1, ["ECU", "Layer", "Technology", "Responsible team"]),
                                  (2, ["`radar-ecu`", "Middleware", "CAPI", "AP-COM, AP-LCM"])]}}
        self.assertEqual(u.stack_owners(d2), {"radar-ecu": {"AP-COM", "AP-LCM"}})

    def test_D19_ecu_catalogue_teams(self):
        """v0.19.25 (PO, 2026-11-10): every ECU of the catalogue (config.yaml liverun.ecu_runtime) carries the minimum
        to be classified (platform + app teams, all known); CHK-27 checks §11.3 against it, CHK-28 flags unknown ECUs."""
        sys.path.insert(0, str(SCRIPTS))
        import uc_tools as u
        cat = u.ecu_catalog()
        for e in ("score-adas", "xcom-gateway", "aaos-cluster", "carla-sim", "vcu", "opensovd-gateway",
                  "radar-fusion-capi"):
            self.assertTrue(cat.get(e), f"{e} has no teams")
            self.assertFalse(cat[e] - u.TEAMS - u.APP_TEAMS, f"{e}: unknown teams")
        self.assertIn("SCORE-DIAG", cat["opensovd-gateway"])
        self.assertIn("sw-app-adas", cat["radar-fusion-capi"])
        self.assertFalse({t for t in cat["xcom-gateway"] if t.startswith("SCORE-")})   # runs no S-CORE
        doc = {"ecus_section3": [{"ecu": "score-adas"}, {"ecu": "new-ecu"}],
               "tables": {"11.3": [(1, ["ECU", "Layer", "Technology", "Responsible team"]),
                                   (2, ["`score-adas`", "Middleware", "mw::com", "SCORE-COM, AP-COM"]),
                                   (3, ["`new-ecu`", "Middleware", "x", "XV-XCOM"])]}}
        f = {(s, r, m.split(":")[0]) for s, r, m in u.catalog_teams_check(doc)}
        self.assertEqual(f, {("error", "CHK-27", "§11.3 ECU 'score-adas'"),
                             ("warning", "CHK-28", "ECU 'new-ecu' has no entry with `teams` in the ECU catalogue (config.yaml "
                                                   "liverun.ecu_runtime)")})
        self.assertIn("AP-COM", [m for s, r, m in u.catalog_teams_check(doc) if r == "CHK-27"][0])

class K_Platform(unittest.TestCase):
    """v0.19 certified platforms: impact, pin, propose, the B2 check, certification and the PO-only release."""

    def setUp(self):
        self.h = Home()
        pd = self.h.d / "platforms/plat-t"
        (pd / "versions").mkdir(parents=True)
        (pd / "platform.yaml").write_text(yaml.safe_dump({
            "id": "plat-t", "title": "test platform", "ecus": ["ecu-p"],
            "components": [{"name": "mw-config", "team": "MW", "repo": "vecu/mw", "paths": ["mw/config/**"]}],
            "image": {"name": "xverse-platform/plat-t"},
            "certification": {"suite": [{"name": "suite", "cmd": "true"}],
                              "consumer": [{"name": "cons", "cmd": "echo {req} > {out}/marker"}]}}))
        (pd / "versions/1.0.yaml").write_text(yaml.safe_dump({"version": "1.0", "status": "baseline", "consumers": []}))
        self.pk = self.h.ws / "10-teams/packages.yaml"
        self.pk.parent.mkdir(parents=True)
        self.packages(["app/src/**"])

    def tearDown(self):
        self.h.close()

    def packages(self, owned):
        self.pk.write_text(yaml.safe_dump({"packages": [
            {"key": "ecu-p/sw-xverse-app/x/NA", "ecu": "ecu-p", "repo": "vecu/mw", "owned_paths": owned}]}))

    def np(self, *args):
        return sh(sys.executable, self.h.d / "scripts/nivi_platform.py", *args, env=self.h.env)

    def vers(self, v):
        return yaml.safe_load((self.h.d / f"platforms/plat-t/versions/{v}.yaml").read_text())

    def test_K1_app_only_feature_pins_the_baseline_and_passes(self):
        self.assertIn("unchanged (v1.0)", self.np("impact", "REQ-T").stdout)
        self.assertEqual(self.np("pin", "REQ-T").returncode, 0)
        pins = yaml.safe_load((self.h.ws / "04-readiness/platforms.yaml").read_text())
        self.assertEqual(pins["plat-t"]["version"], "1.0")
        self.assertEqual([c["req"] for c in self.vers("1.0")["consumers"]], ["REQ-T"])
        self.assertEqual(self.np("check", "REQ-T").returncode, 0)

    def test_K2_platform_change_needs_a_candidate(self):
        self.packages(["app/src/**", "mw/config/**"])
        self.assertIn("changes platform plat-t", self.np("impact", "REQ-T").stdout)
        self.assertEqual(self.np("check", "REQ-T").returncode, 0, "no pins: a pre-v0.19 request is not enforced")
        self.np("pin", "REQ-T")
        p = self.np("check", "REQ-T")
        self.assertEqual(p.returncode, 1)
        self.assertIn("propose REQ-T", p.stdout)
        self.assertIn("v1.0 → v1.1", self.np("propose", "REQ-T").stdout)
        self.assertEqual(self.vers("1.1")["status"], "candidate")
        self.assertEqual(self.np("check", "REQ-T").returncode, 0)
        self.assertIn("v1.1 (candidate)", self.np("propose", "REQ-T").stdout, "propose is idempotent")
        self.assertFalse((self.h.d / "platforms/plat-t/versions/1.2.yaml").exists())

    def test_K3_certify_then_release_by_the_po_only(self):
        self.packages(["mw/config/**"])
        self.np("pin", "REQ-T")
        self.np("propose", "REQ-T")
        self.assertNotEqual(self.np("release", "plat-t", "1.1", "--by", "PO").returncode, 0, "not certified yet")
        self.assertEqual(self.np("certify", "plat-t", "1.1").returncode, 0)
        self.assertEqual(self.vers("1.1")["status"], "certified")
        p = self.np("release", "plat-t", "1.1", "--by", "NIVI autonomous policy")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("PO decision", p.stderr)
        self.assertEqual(self.np("release", "plat-t", "1.1", "--by", "PO").returncode, 0)
        self.assertEqual(self.vers("1.1")["status"], "released")
        self.assertEqual((self.h.d / "platforms/plat-t/LATEST").read_text().strip(), "1.1")

    def test_K4_a_failing_suite_blocks_certification(self):
        f = self.h.d / "platforms/plat-t/platform.yaml"
        d = yaml.safe_load(f.read_text())
        d["certification"]["suite"][0]["cmd"] = "false"
        f.write_text(yaml.safe_dump(d))
        self.packages(["mw/config/**"])
        self.np("pin", "REQ-T")
        self.np("propose", "REQ-T")
        self.assertEqual(self.np("certify", "plat-t", "1.1").returncode, 1)
        self.assertEqual(self.vers("1.1")["status"], "candidate")

    def test_K5_b2_check_packages_runs_the_platform_check(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        body = src[src.index("def check_packages"):src.index("def check_architecture")]
        self.assertIn("nivi_platform.check(r.req)", body)


def bundles():
    out = []
    for req in sorted((LIVE / "requests").glob("REQ-*/state.yaml")):
        ws = Path(yaml.safe_load(req.read_text()).get("workspace") or "/nonexistent")
        st = ws / ".phaseb/state.yaml"
        if not st.exists():
            continue
        runs = (yaml.safe_load(st.read_text()) or {}).get("runs", {})
        last = [x for x in runs.get("integration", []) if x.get("pass")][-1:]
        for x in last:
            b = ws / "20-ecu-integration/runs" / x["run"]
            if (b / "manifest.yaml").exists():
                out.append(b)
    return out


class P_Recorded(unittest.TestCase):
    def test_P1_recorded_bundles_still_replayable(self):
        bs = bundles()
        if not bs:
            self.skipTest("no recorded integration bundle")
        for b in bs:
            p = sh(PHASEB, "replay", b, "--dry-run")
            self.assertNotIn("MISSING", p.stdout, f"{b}: a recorded commit is gone\n{p.stdout}")

    @unittest.skipUnless(os.environ.get("NIVI_SLOW"), "NIVI_SLOW=1: rebuild + retest in Docker")
    def test_P2_replay_gives_the_recorded_verdicts(self):
        for b in bundles():
            p = sh(PHASEB, "replay", b)
            self.assertEqual(p.returncode, 0, p.stdout[-2000:])
            self.assertNotIn("DIFFERENT", p.stdout)


# ───────────────────────────── R: promote (v0.23, constitution 1.11 rule 5)

class R_Promote(unittest.TestCase):
    def test_R1_push_needs_the_explicit_yes(self):
        p = sh(sys.executable, SCRIPTS / "promote.py", "push", "REQ-000")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("explicit yes", p.stderr)

    def test_R2_agents_can_never_promote(self):
        ev = json.dumps({"tool_name": "Bash", "tool_input": {"command": "python3 scripts/promote.py push REQ-1 --yes --by x"}})
        p = subprocess.run([sys.executable, str(SCRIPTS / "agent-guard.py")], input=ev, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2, p.stderr)

    def test_R3_pin_rewrites_versions_only(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("promote_under_test", SCRIPTS / "promote.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        text = "repositories:\n  # vECUs\n  vecu/a:\n    type: git\n    url: u1\n    version: main\n  b:\n    type: git\n    url: u2\n    version: v1\n"
        e = m.entries(text)
        self.assertEqual(sorted(e), ["b", "vecu/a"])
        self.assertEqual(text.splitlines()[e["vecu/a"][0]].strip(), "version: main")


class T_TokenMeter(unittest.TestCase):
    """v0.23 scripts/tokenmeter.py: read-only token meter of the board (no LLM)."""

    def setUp(self):
        import importlib
        self.tm = importlib.import_module("tokenmeter")
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _line(self, mid, ts, inp, cc, cr, out):
        return json.dumps({"type": "assistant", "timestamp": ts, "message": {"id": mid, "usage": {
            "input_tokens": inp, "cache_creation_input_tokens": cc, "cache_read_input_tokens": cr,
            "output_tokens": out}}}) + "\n"

    def test_T1_last_usage_per_message_wins_and_reads_incrementally(self):
        f = self.d / "s.jsonl"
        f.write_text(self._line("m1", "2026-11-11T10:00:00Z", 1, 10, 100, 5)
                     + self._line("m1", "2026-11-11T10:00:01Z", 1, 10, 100, 50))
        self.assertEqual(self.tm.messages(f)["m1"][1:], (11, 100, 50))
        with open(f, "a") as h:
            h.write(self._line("m2", "2026-11-11T10:00:05Z", 0, 0, 1000, 7) + '{"half": ')
        self.assertEqual(len(self.tm.messages(f)), 2)          # half-written line kept for the next read

    def test_T2_since_until_rates_and_finished_sessions(self):
        f = self.d / "a.jsonl"
        f.write_text(self._line("old", "2026-11-11T09:00:00Z", 0, 0, 999, 9)
                     + self._line("x", "2026-11-11T10:00:00Z", 0, 100, 900, 10))
        now = self.tm._ts("2026-11-11T10:00:30Z")
        s = self.tm.summarize([(f, "A")], since=self.tm._ts("2026-11-11T09:30:00Z"), now=now,
                              finished=[(None, {"input_tokens": 0, "cache_creation_input_tokens": 0,
                                                "cache_read_input_tokens": 2000, "output_tokens": 40})])
        self.assertEqual(s["total"]["A"]["context"], 1000)
        self.assertEqual(s["total"]["B"]["output"], 40)
        self.assertEqual(s["total"]["all"]["context"], 3000)
        self.assertAlmostEqual(s["rate"]["60s"]["context"], round(1000 / 60, 1))
        self.assertEqual(s["idle_s"], 30)

    def test_T3_forecast_scales_finished_requests_per_package(self):
        req = self.d / "requests"
        for rid, ws, steps, tok, pk in (("REQ-001", "w1", {"H2": "done"}, 70e6, 7), ("REQ-002", "w2", {}, None, 3)):
            (req / rid).mkdir(parents=True)
            (self.d / ws / ".phaseb").mkdir(parents=True)
            (req / rid / "state.yaml").write_text(yaml.safe_dump({"id": rid, "workspace": str(self.d / ws)}))
            (self.d / ws / ".phaseb" / "state.yaml").write_text(yaml.safe_dump(
                {"steps": steps, "tokens": {"context": tok} if tok else {}, "packages": {f"p{i}": {} for i in range(pk)}}))
        f = self.tm.forecast(self.d / "w2", req, "REQ-002", spent_b=5e6)
        self.assertEqual(f["phase_b_context"], 30_000_000)
        self.assertEqual(f["remaining"], 25_000_000)
        self.assertIn("REQ-001", f["basis"])

    def test_T4_board_serves_the_meter_read_only(self):
        src = (SCRIPTS / "nivi-board.py").read_text()
        self.assertIn('"/api/tokens"', src)
        tm = (SCRIPTS / "tokenmeter.py").read_text()
        for w in ("write_text(", ".unlink(", "subprocess"):
            self.assertNotIn(w, tm, f"tokenmeter.py must stay read-only ({w})")


class T_BoardPhaseA(unittest.TestCase):
    """v0.23.3: every Phase A step of the /nivi flow is known to the board, and an unknown A<n> step never blanks it."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("nivi_board", SCRIPTS / "nivi-board.py")
        self.b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.b)

    def test_T5_all_phase_a_steps_listed(self):
        for step in ("0-triage", "A2-interview", "A3-sys2", "A4-sys3", "A4f-interaction", "A5-review", "A6-plan",
                     "A6s-spec-sim", "A7-readiness", "H1"):
            self.assertIn(step, self.b.PHASE_A)

    def test_T6_unknown_step_maps_to_its_number(self):
        i = self.b.phase_a_index("A6x-future-step")
        self.assertEqual(self.b.PHASE_A[i][:2], "A6")
        self.assertEqual(self.b.phase_a_index("nonsense"), -1)
        self.assertEqual(self.b.phase_a_index("nonsense", in_b=True), len(self.b.PHASE_A))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class T_TeamQuestions(unittest.TestCase):     # v0.23.14 team questions answered on the board, other teams keep going
    def test_TQ1_park_answer_resume(self):
        sys.path.insert(0, str(SCRIPTS))
        import threading
        import time as _t
        import phaseb as pb
        d = Path(tempfile.mkdtemp())

        class R:
            def __init__(s):
                s.dir, s.st, s.lines = d, {"packages": {}, "decisions": {}}, []

            def save(s):
                with pb.LOCK:          # like Run.save: the real lock (0.23.14 deadlocked on it)
                    pass

            def log(s, m):
                with pb.LOCK:
                    s.lines.append(m)

            def decision(s, n):
                return s.st["decisions"].pop(n, None)
        r = R()
        pk = [{"key": "e/A", "repo": "a"}, {"key": "e/B", "repo": "b"}]
        calls = []

        def fake_crew(r_, p):
            calls.append(p["key"])
            if p["key"] == "e/A" and r_.decision("crew:e/A") is None:
                raise pb.Human("crew:e/A", "e/A: review rounds over", ["Give more", "Stop here"])
            _t.sleep(0.2)
            r_.st["packages"][p["key"]] = {"phase": "done"}
        old = (pb.crew, pb.in_stage, pb.early_integration, pb.advise)
        pb.crew, pb.in_stage, pb.early_integration, pb.advise = fake_crew, (lambda r_: pk), (lambda r_, k: []), (lambda *a: None)

        def answer():
            while "crew:e/A" not in (r.st.get("team_questions") or {}):
                _t.sleep(0.1)
            (d / "inbox").mkdir(exist_ok=True)
            (d / "inbox" / "1.json").write_text(json.dumps({"node": "crew:e/A", "choice": "Give more", "by": "test"}))
        th = threading.Thread(target=answer)
        th.start()
        try:
            self.assertEqual(pb.step_crews(r), pb.DONE)
        finally:
            pb.crew, pb.in_stage, pb.early_integration, pb.advise = old
            th.join(5)
        self.assertEqual(calls.count("e/A"), 2)              # asked, then resumed after the answer
        self.assertEqual(calls.count("e/B"), 1)              # the other team was never stopped
        self.assertEqual(r.st["team_questions"]["crew:e/A"]["decided"], "Give more")
        self.assertTrue(any(x.startswith("TEAM QUESTION crew:e/A") for x in r.lines))
        self.assertTrue(any(x.startswith("TEAM DECISION crew:e/A -> Give more") for x in r.lines))
        self.assertFalse(list((d / "inbox").glob("*.json")))
        shutil.rmtree(d)

    def test_TQ2_own_answer_and_advice(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        d = Path(tempfile.mkdtemp())
        (d / "ws" / "10-teams" / "e" / "A").mkdir(parents=True)
        (d / "events.log").write_text("x e/A something\n")

        class R:
            def __init__(s):
                s.dir, s.ws, s.root, s.lines = d, d / "ws", d, []
                s.st = {"packages": {"e/A": {"feedback": "old"}}, "decisions": {},
                        "team_questions": {"crew:e/A": {"node": "crew:e/A", "pkg": "e/A", "question": "e/A: stuck",
                                                        "options": ["Give more", "Stop here"], "context": ""}}}

            def save(s):
                with pb.LOCK:
                    pass

            def log(s, m):
                with pb.LOCK:
                    s.lines.append(m)

            def llm(s, *a, **k):
                return {"cause": "dependency", "diagnosis": "waits for B", "recommended": "Build helper",
                        "suggestions": [{"label": "Build helper", "base": "Give more", "instruction": "write x", "why": "y"},
                                        {"label": "Bad", "base": "not an option", "instruction": "z"}]}
        r = R()
        old = pb.clone_of
        pb.clone_of = lambda r_, p: d
        try:
            pb.advise(r, pb.Human("crew:e/A", "e/A: stuck", ["Give more", "Stop here"]), {"key": "e/A"})
        finally:
            pb.clone_of = old
        adv = r.st["team_questions"]["crew:e/A"]["advice"]
        self.assertEqual([x["label"] for x in adv["suggestions"]], ["Build helper"])   # an invalid base is dropped
        (d / "inbox").mkdir()
        (d / "inbox" / "1.json").write_text(json.dumps({"node": "crew:e/A", "choice": "Give more", "instruction": "build the helper in hpc_bench/",
                                                        "label": "Your answer", "by": "test"}))
        self.assertEqual(pb.team_answers(r), {"crew:e/A": "Give more"})
        self.assertEqual(r.st["decisions"]["crew:e/A"], "Give more")
        self.assertIn("build the helper in hpc_bench/", r.st["packages"]["e/A"]["po_note"])
        self.assertTrue(list((d / "ws" / "10-teams" / "e" / "A").glob("po-decision-*.md")))
        shutil.rmtree(d)


class T_Flows21(unittest.TestCase):     # v0.23.21 flow audit: PO answers reach the right role, no lost rounds, no dead run
    def _pb(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        return pb

    def test_F1_crashed_team_is_parked_not_the_run(self):
        import threading
        import time as _t
        pb = self._pb()
        d = Path(tempfile.mkdtemp())

        class R:
            def __init__(s):
                s.dir, s.st, s.lines = d, {"packages": {}, "decisions": {}}, []

            def save(s):
                with pb.LOCK:
                    pass

            def log(s, m):
                with pb.LOCK:
                    s.lines.append(m)
        r = R()
        pk = [{"key": "e/A", "repo": "a"}, {"key": "e/B", "repo": "b"}]
        n = {"e/A": 0}

        def fake_crew(r_, p):
            if p["key"] == "e/A":
                n["e/A"] += 1
                if n["e/A"] == 1:
                    raise RuntimeError("git exploded")
            r_.st["packages"][p["key"]] = {"phase": "done"}
        old = (pb.crew, pb.in_stage, pb.early_integration, pb.advise)
        pb.crew, pb.in_stage, pb.early_integration, pb.advise = fake_crew, (lambda r_: pk), (lambda r_, k: []), (lambda *a: None)

        def answer():
            while "crew:e/A" not in (r.st.get("team_questions") or {}):
                _t.sleep(0.1)
            (d / "inbox").mkdir(exist_ok=True)
            (d / "inbox" / "1.json").write_text(json.dumps({"node": "crew:e/A", "choice": "Retry", "by": "test"}))
        th = threading.Thread(target=answer)
        th.start()
        try:
            self.assertEqual(pb.step_crews(r), pb.DONE)
        finally:
            pb.crew, pb.in_stage, pb.early_integration, pb.advise = old
            th.join(5)
        self.assertEqual(n["e/A"], 2)
        self.assertTrue(list(d.glob("crash-e_A-*.txt")))
        self.assertTrue(any(x.startswith("CREW ERROR e/A") for x in r.lines))
        shutil.rmtree(d)

    def test_F2_policy_never_answers_a_team_question(self):
        pb = self._pb()

        class R:
            st = {}
        self.assertIsNone(pb.auto_choice(R(), pb.Human("crew:e/A", "q", ["Give the test writer 3 more rounds", "Stop here"])))

    def test_F3_po_note_review_numbering_reset(self):
        pb = self._pb()
        ps = {"review_round": 2, "review_bonus": 0, "po_note": "write the SD host test", "tests_accepted": "abc", "blocked": 1}
        pb.more_reviews(ps)
        self.assertEqual(ps["review_bonus"], 2)          # next review is round 3, cap 3 + 2: three more reviews
        self.assertIn("write the SD host test", pb.po_note(ps))
        self.assertEqual(pb.po_note({}), "")
        pb.reset_package(ps)
        self.assertFalse({"po_note", "tests_accepted", "blocked"} & set(ps))
        self.assertIn("TEST WRITER", pb.option_effect("Give the test writer 3 more rounds"))
        self.assertIn("BUILDER", pb.option_effect("Give the builder 3 more Opus attempts"))
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertGreaterEqual(src.count("{po_note(ps)}"), 4)   # test writer, builder, both review prompts
        self.assertNotIn('"review_round": 0})', src)            # no path overwrites code-review-1.md any more


class T_Flows22(unittest.TestCase):     # v0.23.22 audit of B11..H2: every answer is read, nothing blocks the crews
    def _pb(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        return pb

    def test_G1_retry_one_more_loop_is_read(self):
        pb = self._pb()
        d = Path(tempfile.mkdtemp())

        class R:
            def __init__(s):
                s.dir, s.ws, s.root = d, d, d
                s.st = {"decisions": {"integration-red": "Retry one more loop"}, "loops": {"integration": 2},
                        "packages": {"e/A": {"phase": "done"}}, "steps": {}}
                s.lines = []

            def save(s):
                pass

            def log(s, m):
                s.lines.append(m)

            def decision(s, n):
                return s.st["decisions"].pop(n, None)

            def llm(s, *a, **k):
                return {"cause": "package", "package": "e/A", "text": "x"}
        r = R()
        with self.assertRaises(pb.Rewind):
            pb.route_failure(r, "integration", d, "log", 2)
        self.assertEqual(r.st["loops"]["integration-extra"], 1)
        self.assertEqual(r.st["packages"]["e/A"]["phase"], "build")
        r.st["decisions"]["integration-red"] = "Open a CHANGE request"
        with self.assertRaises(pb.Human) as h:
            pb.route_failure(r, "integration", d, "log", 3)
        self.assertIn("CHANGE", h.exception.question)
        shutil.rmtree(d)

    def test_G2_early_integration_does_not_block_answers(self):
        import threading
        import time as _t
        pb = self._pb()
        d = Path(tempfile.mkdtemp())

        class R:
            def __init__(s):
                s.dir, s.st, s.lines = d, {"packages": {}, "decisions": {}}, []

            def save(s):
                with pb.LOCK:
                    pass

            def log(s, m):
                with pb.LOCK:
                    s.lines.append(m)

            def decision(s, n):
                return s.st["decisions"].pop(n, None)
        r = R()
        pk = [{"key": "e/A", "repo": "a"}, {"key": "e/B", "repo": "b"}]
        t = {}

        def fake_crew(r_, p):
            if p["key"] == "e/B" and r_.decision("crew:e/B") is None:
                raise pb.Human("crew:e/B", "e/B: stuck", ["Give more", "Stop here"])
            if p["key"] == "e/B":
                t["b_resumed"] = _t.time()
            r_.st["packages"][p["key"]] = {"phase": "done"}

        def slow_int(r_, key):
            t.setdefault("int_start", _t.time())
            _t.sleep(4 if key == "e/A" else 0)
            t.setdefault("int_end", _t.time())
            return []
        old = (pb.crew, pb.in_stage, pb.early_integration, pb.advise)
        pb.crew, pb.in_stage, pb.early_integration, pb.advise = fake_crew, (lambda r_: pk), slow_int, (lambda *a: None)

        def answer():
            while "int_start" not in t or "crew:e/B" not in (r.st.get("team_questions") or {}):
                _t.sleep(0.05)
            (d / "inbox").mkdir(exist_ok=True)
            (d / "inbox" / "1.json").write_text(json.dumps({"node": "crew:e/B", "choice": "Give more", "by": "test"}))
        th = threading.Thread(target=answer)
        th.start()
        try:
            self.assertEqual(pb.step_crews(r), pb.DONE)
        finally:
            pb.crew, pb.in_stage, pb.early_integration, pb.advise = old
            th.join(5)
        self.assertLess(t["b_resumed"], t["int_end"])     # the answer was applied while the integration still ran
        shutil.rmtree(d)

    def test_G3_sources(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('r.st["decisions"].pop(h.node, None)', src)          # a re-asked node drops its old answer
        self.assertIn('r.decision("B14-runtime-red")', src)
        self.assertIn("LIVE_RETRY", src)
        self.assertIn('x["pass"] or x.get("not_run")', src)
        self.assertIn("system tests not run", src)


class T_Robust(unittest.TestCase):       # v0.23.19 professional robustness: no silent hang, no pointless loops
    def _pb(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        return pb

    def test_R1_watchdog_reports_a_held_lock(self):
        import threading
        pb = self._pb()
        d = Path(tempfile.mkdtemp())

        class R:
            dir = d
        held, stop = threading.Event(), threading.Event()

        def hold():
            with pb.LOCK:
                held.set()
                stop.wait(10)
        th = threading.Thread(target=hold)
        th.start()
        held.wait(2)
        pb.ACT[123] = {"pkg": "e/A", "what": "builder session 001", "since": 0}
        hb = threading.Thread(target=pb.watchdog, args=(R, stop), kwargs={"interval": 0.05, "lock_wait": 0.05, "stall_after": 2})
        hb.start()
        for _ in range(100):
            if list(d.glob("stacks-*.txt")):
                break
            import time as _t
            _t.sleep(0.05)
        stop.set()
        th.join(5)
        hb.join(5)
        pb.ACT.pop(123, None)
        self.assertTrue(list(d.glob("stacks-*.txt")), "no stack dump for a held lock")
        self.assertIn("WATCHDOG Phase B is stuck", (d / "events.log").read_text())
        hbj = json.loads((d / "heartbeat.json").read_text())
        self.assertEqual(hbj["teams"][0]["pkg"], "e/A")
        shutil.rmtree(d)

    def test_R2_back_to_test_writer_offered_and_lock_reentrant(self):
        pb = self._pb()
        d = Path(tempfile.mkdtemp())

        class R:
            def __init__(s):
                s.dir, s.st, s.lines = d, {"decisions": {}}, []

            def save(s):
                with pb.LOCK:
                    pass

            def log(s, m):
                with pb.LOCK:
                    s.lines.append(m)
        r = R()
        r.st["packages"] = {"e/A": {"phase": "review"}, "e/T": {"phase": "red"}}
        old = pb.advise
        pb.advise = lambda *a: None
        try:
            pb.post_team_question(r, pb.Human("crew:e/T", "e/T: network", ["Retry the red check", "Stop here"]), {"key": "e/T"})
            pb.post_team_question(r, pb.Human("crew:e/A", "e/A: review REJECT", ["Accept", "Give the builder 3 more Opus attempts", "Stop here"]), {"key": "e/A"})
        finally:
            pb.advise = old
        self.assertEqual(r.st["team_questions"]["crew:e/A"]["options"],
                         ["Accept", "Give the builder 3 more Opus attempts", pb.BACK_TO_TESTS, "Stop here"])
        self.assertEqual(r.st["team_questions"]["crew:e/T"]["options"], ["Retry the red check", "Stop here"])  # not in tests/red
        self.assertIn("TEST WRITER", r.st["team_questions"]["crew:e/A"]["effects"][pb.BACK_TO_TESTS])
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn("LOCK = threading.RLock()", src)
        self.assertIn("if d == BACK_TO_TESTS:", src)
        shutil.rmtree(d)

    def test_R3_review_reuse_and_verdict_retry_and_script_timeout(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('its verdict {res[\'status\']} stands (no review session)', src)
        self.assertIn("the review session ended without a verdict", src)
        self.assertIn("timeout=timeout or SCRIPT_TIMEOUT", src)
        self.assertIn("head_ = tests_key(c, hy)", src)


def _junit(d, fails, ok=("tests.contract.test_hpc_xv_studio::test_ok",)):
    d.mkdir(parents=True, exist_ok=True)
    cases = "".join(f'<testcase classname="{t.split("::")[0]}" name="{t.split("::")[1]}"><failure message="x"/></testcase>' for t in fails)
    cases += "".join(f'<testcase classname="{t.split("::")[0]}" name="{t.split("::")[1]}"/>' for t in ok)
    (d / "junit.xml").write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>")


class T_Circles(unittest.TestCase):       # v0.23.24 no circles: foreign failures and repeats get evidence, not sessions
    OWNER = "tests.contract.test_platform_owner::test_a"
    OWN = "tests.contract.test_hpc_xv_studio::test_card"

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        self.pb, self.d = pb, Path(tempfile.mkdtemp())
        self.saved = {n: getattr(pb, n) for n in ("sh", "harness_cmd", "own_test_files", "baseline_check")}
        pb.own_test_files = lambda *a: {"tests/contract/test_hpc_xv_studio.py"}
        pb.harness_cmd = lambda r, p, out=None, quick=False: ["check", str(out)]

        class R:
            def __init__(s):
                s.st, s.lines = {}, []

            def save(s):
                pass

            def log(s, m):
                s.lines.append(m)
        self.r = R()

    def tearDown(self):
        for n, v in self.saved.items():
            setattr(self.pb, n, v)
        shutil.rmtree(self.d)

    def _rerun(self, fails):
        def fake_sh(cmd, **k):
            out = Path(cmd[1])
            _junit(out, fails)
            return subprocess.CompletedProcess(cmd, 1 if fails else 0, "", "")
        self.pb.sh = fake_sh

    def test_C1_foreign_flaky_passes_on_rerun_without_a_session(self):
        out = self.d / "build-1"
        _junit(out, [self.OWNER])
        self._rerun([])
        ps = {}
        rc, _ = self.pb.foreign_triage(self.r, {"key": "x/S"}, None, {}, None, ps, out, 1, "crew:x/S")
        self.assertEqual(rc, 0)
        self.assertEqual(ps["flaky"], [self.OWNER])

    def test_C2_foreign_still_red_asks_with_baseline_evidence(self):
        out = self.d / "build-1"
        _junit(out, [self.OWNER])
        self._rerun([self.OWNER])
        self.pb.baseline_check = lambda r, p, ids: sorted(ids)      # fails on the baseline too
        ps = {}
        with self.assertRaises(self.pb.Human) as h:
            self.pb.foreign_triage(self.r, {"key": "x/S"}, None, {}, None, ps, out, 1, "crew:x/S")
        self.assertIn("BASELINE", h.exception.question)
        self.assertEqual(h.exception.options[0], self.pb.FOREIGN_KR)
        self.assertEqual(ps["foreign_fails"], [self.OWNER])
        # accepted known red: the next check treats them as green
        rc, _ = self.pb.foreign_triage(self.r, {"key": "x/S"}, None, {"known_red": [self.OWNER]}, None, {}, out, 1, "crew:x/S")
        self.assertEqual(rc, 0)

    def test_C3_own_failure_goes_to_the_builder_with_the_foreign_list(self):
        out = self.d / "build-1"
        _junit(out, [self.OWN, self.OWNER])
        rc, note = self.pb.foreign_triage(self.r, {"key": "x/S"}, None, {}, None, {}, out, 1, "crew:x/S")
        self.assertEqual(rc, 1)
        self.assertIn("test_platform_owner", note)

    def test_C4_same_failures_twice_is_a_circle(self):
        self.pb.baseline_check = lambda r, p, ids: []                # they pass on the baseline: the change breaks them
        ps = {}
        for n in (1, 2):
            out = self.d / f"build-{n}"
            _junit(out, [self.OWN])
            if n == 1:
                self.pb.circle_check(self.r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")    # first time: no question
            else:
                with self.assertRaises(self.pb.Human) as h:
                    self.pb.circle_check(self.r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")
        self.assertIn("moving in circles", h.exception.question)
        # v0.24.2: own new tests are not at the baseline: no baseline "PASS" claim, no baseline run for them
        self.assertIn("own new tests", h.exception.question)
        self.assertNotIn("PASS on the baseline", h.exception.question)
        self.assertNotIn(self.pb.FOREIGN_KR, h.exception.options)

    def test_C8_foreign_circle_and_path_blocked_builder(self):
        called = []
        self.pb.baseline_check = lambda r, p, ids: called.append(sorted(ids)) or []
        ps = {"needs_paths": ["a/security/files.py"], "last_blocked": "fix is outside the owned paths"}
        for n in (1, 2):
            out = self.d / f"build-{n}"
            _junit(out, [self.OWN, self.OWNER])
            if n == 1:
                self.pb.circle_check(self.r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")
            else:
                with self.assertRaises(self.pb.Human) as h:
                    self.pb.circle_check(self.r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")
        self.assertEqual(called, [[self.OWNER]])                    # only the foreign test runs on the baseline
        self.assertIn("PASS on the baseline", h.exception.question)
        self.assertIn("blocked", h.exception.question)
        self.assertIn("Add these paths to the package's owned paths", h.exception.options)

    def test_C9_path_blocked_builder_asks_even_when_the_check_is_red(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('if res["status"] == "blocked" and not str(fail or "").startswith("you changed files outside"):', src)

    def test_C6_delta_to_the_baseline(self):
        pb = self.pb
        self.r.st = {"runs": {"baseline": {"s": {"red_ids": [self.OWNER]}}}}
        p = {"key": "x/S", "repo": "s"}
        out = self.d / "c"
        _junit(out, [self.OWNER])
        self.assertEqual(pb.delta_rc(self.r, p, {}, out, 1), (0, set()))           # only baseline red: green
        _junit(out, [self.OWNER, self.OWN])
        self.assertEqual(pb.delta_rc(self.r, p, {}, out, 1), (1, {self.OWN}))      # a test green at baseline fails
        self.assertEqual(pb.delta_rc(self.r, p, {}, self.d / "nojunit", 2), (2, None))   # build failure stays red
        rc, _ = pb.foreign_triage(self.r, p, None, {}, None, {}, out.parent / "x", 0, "crew:x/S")
        self.assertEqual(rc, 0)
        out2 = self.d / "c2"
        _junit(out2, [self.OWNER])
        self.assertEqual(pb.foreign_triage(self.r, p, None, {}, None, {}, out2, 1, "crew:x/S")[0], 0)   # no rerun needed

    def test_C7_baseline_red_file_and_sources(self):
        pb = self.pb
        self.r.ws = self.d
        pb.write_baseline_red(self.r, "a/b", "0123456789ab", ["t1", "t2"], ["t2"], [["t1"], ["t1", "t2"]])
        txt = pb.baseline_red_file(self.r, "a/b").read_text()
        self.assertIn("`t2` (flaky", txt)
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('LIM.get("baseline_runs", 3)', src)
        self.assertGreaterEqual(src.count("{baseline_note(r, p)}"), 2)              # test writer + builder are told
        self.assertIn("rc_b, left_b = delta_rc(", src)                             # B11 uses the delta too

    def test_C5_known_red_block_rewritten(self):
        t = "image: x\nknown_red:\n- a\n- b\ntest:\n  cmd: y\n"
        out = self.pb._replace_known_red(t, ["a", "b", "c"])
        self.assertEqual(yaml.safe_load(out)["known_red"], ["a", "b", "c"])
        self.assertEqual(yaml.safe_load(out)["test"]["cmd"], "y")


class T_HeavySlot(unittest.TestCase):    # v0.23.23 heavy harness runs take turns on the machine
    def _hz(self):
        sys.path.insert(0, str(SCRIPTS))
        import harness as hz
        return hz

    def test_H1_one_heavy_run_at_a_time_and_waiter_visible(self):
        import threading
        import time as _t
        hz = self._hz()
        d = Path(tempfile.mkdtemp())
        old = hz.SLOT_DIR
        hz.SLOT_DIR = d
        ev, seen = [], {}
        try:
            def first():
                with hz.heavy_slot("check studio"):
                    ev.append(("a-in", _t.time()))
                    _t.sleep(2)
                    seen["holder"] = json.loads((d / "heavy-slot.json").read_text())["what"]
                    seen["waiters"] = [json.loads(f.read_text()).get("held_by") for f in (d / "heavy-wait").glob("*.json")]
                    ev.append(("a-out", _t.time()))
            t = threading.Thread(target=first)
            t.start()
            _t.sleep(0.3)
            with hz.heavy_slot("integrate s-core"):
                ev.append(("b-in", _t.time()))
            t.join(10)
        finally:
            hz.SLOT_DIR = old
        order = [e[0] for e in sorted(ev, key=lambda x: x[1])]
        self.assertEqual(order, ["a-in", "a-out", "b-in"])            # b waited for a
        self.assertEqual(seen["holder"], "check studio")
        self.assertEqual(seen["waiters"], ["check studio"])           # the waiter says who holds the slot
        self.assertFalse((d / "heavy-slot.json").exists())
        shutil.rmtree(d)

    def test_H2_who_is_heavy(self):
        hz = self._hz()
        self.assertTrue(hz.is_heavy({"heavy": True}, "check"))
        self.assertTrue(hz.is_heavy({"heavy": True}, "integrate"))
        self.assertTrue(hz.is_heavy({"heavy": True}, "test"))          # B1 baseline runs take turns too (v0.24.1)
        self.assertFalse(hz.is_heavy({"heavy": True}, "check", quick=True))   # an agent's quick level never waits
        self.assertFalse(hz.is_heavy({}, "check"))
        self.assertFalse(hz.is_heavy({"heavy": True}, "build"))
        src = (SCRIPTS / "harness.py").read_text()
        self.assertIn('agent = a.cmd == "check" and not a.out', src)
        self.assertIn("--local_cpu_resources", src)
        for f in ("xverse-studio.yaml", "vecu-s-core.yaml"):
            self.assertTrue(yaml.safe_load((LIVE / "harness" / f).read_text()).get("heavy"), f)


class T_CpuShare(unittest.TestCase):     # v0.23.20 CPU share per test container
    def test_C1_run_cpus_and_default(self):
        sys.path.insert(0, str(SCRIPTS))
        import harness
        self.assertEqual(harness.run_extras({"run": {"cpus": 7}})[:2], ["--cpus", "7"])
        dflt = harness.run_extras({})
        self.assertTrue(dflt == [] or dflt[0] == "--cpus")      # config limits.harness_cpus (8 on this machine)


class T_Verdict(unittest.TestCase):
    """v0.24.2: review verdict stated in the summary / VERDICT line is read (REQ-002 XV-STUDIO 085-087)."""
    def test_V1_infer(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        f = pb.infer_verdict
        self.assertEqual(f({"status": "done", "summary": "REJECT: F1 fixed"})["status"], "REJECT")
        self.assertEqual(f({"status": "done", "summary": "Delta round 5: REJECT. x"})["status"], "REJECT")
        self.assertEqual(f({"status": "done", "summary": "x", "text": "a\nVERDICT: APPROVE"})["status"], "APPROVE")
        self.assertEqual(f({"status": "done", "summary": "previous REJECT findings fixed"})["status"], "done")


class T_StudioAsk(unittest.TestCase):
    """v0.24.3: with studio_runs: ask the autonomous policy never answers B13-studio (REQ-002 02:48)."""
    def test_S1_policy_leaves_studio_run_to_the_po(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        saved = pb.settings_of
        try:
            class R:
                req, st = "REQ-X", {}
            h = pb.Human("B13-studio", "q", [pb.STUDIO_RUN_NOW, pb.STUDIO_SKIP, "Stop here"])
            pb.settings_of = lambda req: {"studio_runs": "ask"}
            self.assertIsNone(pb.auto_choice(R(), h))
            pb.settings_of = lambda req: {"studio_runs": "auto"}
            self.assertIsNotNone(pb.auto_choice(R(), h))
        finally:
            pb.settings_of = saved


class T_ContextBudget(unittest.TestCase):
    """2026-11-14 (PO: "implement as many points as possible"): lessons become code — L-22 bench auto-skip, L-24
    replaced containers, the Studio dry check, knowledge budgets, harvest distils."""
    def _pb(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        return pb

    def test_B1_bench_without_enrolment_skips_studio_tests(self):
        pb = self._pb()
        with tempfile.TemporaryDirectory() as d:
            logs = []

            class R:
                root, req = Path(d), "REQ-X"
                st = {}

                def decision(self, n):
                    return None

                def log(self, m):
                    logs.append(m)
            saved = pb.studio_busy, pb.settings_of
            try:
                pb.studio_busy = lambda: ""
                pb.settings_of = lambda req: {"studio_runs": "ask"}
                r = R()
                pb.studio_gate(r, [{"test": "SYS-T-07"}])            # no enrolment: no PO question
                self.assertTrue(r.st["studio_skipped"])
                self.assertEqual(r.st["studio_skip_reason"], pb.BENCH_NOT_ENROLLED)
                self.assertTrue(any("L-22" in m for m in logs))
                (Path(d) / "studio-data").mkdir()
                (Path(d) / "studio-data" / "autoverse-installation.private.json").write_text("{}")
                r2 = R()
                with self.assertRaises(pb.Human):                     # enrolled bench: the PO is asked again
                    pb.studio_gate(r2, [{"test": "SYS-T-07"}])
            finally:
                pb.studio_busy, pb.settings_of = saved

    def test_H1_replaced_containers_from_card_contracts(self):
        pb = self._pb()
        with tempfile.TemporaryDirectory() as d:
            b = Path(d) / "xverse-studio/services/studio-api/src/xverse_studio/blueprints"
            b.mkdir(parents=True)
            (b / "autoverse-hpc-contract.json").write_text(json.dumps({"realization": {"replaces": "old-ecu-1"}}))
            (b / "other-contract.json").write_text(json.dumps({"x": [{"replaces": ["a", "b"]}]}))

            class R:
                root = Path(d)
            self.assertEqual(pb.replaced_containers(R()), ["a", "b", "old-ecu-1"])
        src = (SCRIPTS / "liverun.py").read_text()
        self.assertIn("--replaced", src)
        self.assertIn("replaced by the card under test", src)

    def test_P1_studio_preflight_live_verdicts(self):
        sys.path.insert(0, str(SCRIPTS))
        import studio_preflight as sp

        class P:
            def __init__(self, out, rc=0):
                self.stdout, self.stderr, self.returncode = out, "", rc
        saved = sp.subprocess.run
        try:
            def fake(logs):
                return lambda cmd, **k: P("true\n") if cmd[:2] == ["docker", "inspect"] else P(logs)
            sp.subprocess.run = fake("Couldn't connect to: /tmp/vsomeip-0\n[Router] Forwarding Zenoh k -> SOME/IP\n")
            v = {w: s for s, w, _ in sp.live()}
            self.assertEqual(v["live: bridge vsomeip registered with a routing host"], "FAIL")      # PR-007
            self.assertEqual(v["live: SOME/IP -> Zenoh forwarding (ECU events reach the bus)"], "FAIL")
            sp.subprocess.run = fake("[Router] Forwarding Zenoh k -> SOME/IP\n[Router] Forwarding SOME/IP -> Zenoh k\n")
            self.assertTrue(all(s == "OK" for s, _, _ in sp.live()))
        finally:
            sp.subprocess.run = saved
        self.assertIn("MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE", sp.__doc__)       # PR-006 receipts check documented

    def test_K1_knowledge_budgets(self):
        pb = self._pb()
        sys.path.insert(0, str(SCRIPTS))
        import knowledge_lint as kl
        self.assertFalse([f for f in kl.lint(LIVE) if f[0] == "ERROR"], "the repo passes its own knowledge lint")
        self.assertEqual(kl.GUIDE_CAP_KB, pb.GUIDE_CAP_KB)
        with tempfile.TemporaryDirectory() as d:
            g = Path(d) / "knowledge/guides"
            g.mkdir(parents=True)
            (Path(d) / "roles").mkdir()
            (g / "big.md").write_text("x" * (kl.GUIDE_CAP_KB * 1024 + 10))
            (g / "10-factory-lessons.md").write_text("## Active\n" + "".join(f"| L-{i} | r | t |\n" for i in range(30)))
            codes = {f[1] for f in kl.lint(Path(d))}
            self.assertTrue({"E1", "E3"} <= codes)
            kl.HOME = LIVE
            kb, over = pb.pack_budget([g / "big.md"])
            self.assertIn("big.md", over)
        self.assertNotIn("7a. Operating the PO", (LIVE / "knowledge/guides/09-xverse-studio-and-xdl.md").read_text())
        self.assertTrue((LIVE / "knowledge/operator/studio-operations.md").exists())

    def test_G1_harvest_refuses_growth(self):
        sys.path.insert(0, str(SCRIPTS))
        import harvest as hv
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "knowledge/guides/new.md"
            f.parent.mkdir(parents=True)
            f.write_text("y" * (hv.GROWTH_KB * 1024 + 100))
            self.assertGreater(hv.growth(Path(d)), hv.GROWTH_KB * 1024)
            a = Path(d) / "knowledge/archive/story.md"
            a.parent.mkdir(parents=True)
            a.write_text("z" * 50000)
            self.assertLess(hv.growth(Path(d)), hv.GROWTH_KB * 1024 + 200)    # archive does not count


class T_PlatformTree(unittest.TestCase):
    """v0.24.4: Studio rows get PLATFORM_TREE = <try-out root>/platform when it exists (L-18)."""
    def test_P1_platform_env(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        with tempfile.TemporaryDirectory() as d:
            class R:
                root = Path(d)
            self.assertNotIn("PLATFORM_TREE", pb.platform_env(R()))
            (Path(d) / "platform").mkdir()
            self.assertEqual(pb.platform_env(R())["PLATFORM_TREE"], str(Path(d) / "platform"))


class T_QnxGuide(unittest.TestCase):
    """v0.24.5: QNX packages get guide 11 (the PO's QNX/S-CORE/CAPI/Pi knowledge) in their knowledge pack."""
    def test_Q1_guide_exists_and_is_detected(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        self.assertTrue(pb.QNX_GUIDE.exists())
        txt = pb.QNX_GUIDE.read_text()
        for must in ("tmp_discovery", "NEEDED", "override_repository", "net-switch.sh", "Send()"):
            self.assertIn(must, txt)
        saved = pb.harness_of
        try:
            pb.harness_of = lambda r, p: Path("/nonexistent")
            self.assertTrue(pb.is_qnx_package(None, {"ecu": "x"}, {"qnx_build": {}}))
            self.assertTrue(pb.is_qnx_package(None, {"ecu": "hpc-qnx"}, {}))
            self.assertFalse(pb.is_qnx_package(None, {"ecu": "vcu"}, {}))
        finally:
            pb.harness_of = saved


class T_StackCards(unittest.TestCase):
    """v0.24.6: stack cards by the package's stack (QNX 11, SOME/IP 12, S-CORE Linux 13, hygiene 14 always)."""
    def test_K1_cards_by_stack(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        saved = pb.harness_of
        try:
            pb.harness_of = lambda r, p: Path("/nonexistent")
            names = lambda p, hy: [g.name[:2] for g, _ in pb.stack_cards(None, p, hy)]
            self.assertEqual(names({"ecu": "hpc", "team": "SCORE-COM", "repo": "vecu/s-core"}, {"qnx_build": {}}),
                             ["11", "12", "13", "14"])
            self.assertEqual(names({"ecu": "xverse-studio", "team": "XV-STUDIO", "repo": "xverse-studio"}, {}), ["14"])
            self.assertEqual(names({"ecu": "vcu", "team": "X", "repo": "bridges/someip"}, {}), ["12", "14"])
            for g in ("12-someip-across-stacks.md", "13-score-on-linux.md", "14-build-hygiene.md"):
                t = (pb.GUIDES / g).read_text()
                self.assertIn("Layer: stack", t)
        finally:
            pb.harness_of = saved


class T_QnxCheck(unittest.TestCase):
    """v0.25 (L-19): declared QNX build / boot run for real; no SDP = skipped (never passed); junit-qnx.xml is read."""
    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import qnx_check
        self.q = qnx_check
        self.saved = qnx_check.machine

    def tearDown(self):
        self.q.machine = self.saved

    def test_Q1_no_sdp_is_skipped_not_passed(self):
        self.q.machine = lambda: (None, "no QNX SDP on this machine")
        with tempfile.TemporaryDirectory() as d:
            rc = self.q.run_all("t", Path(d), {"qnx_build": {"cmd": "true"}, "qnx_boot": {"archive": "x"}}, d)
            self.assertEqual(rc, 0)
            x = (Path(d) / "junit-qnx.xml").read_text()
            self.assertIn("<skipped", x)
            self.assertNotIn("<failure", x)

    def test_Q2_failure_is_a_junit_failure_phaseb_reads(self):
        with tempfile.TemporaryDirectory() as d:
            self.q.junit(d, [("qnx_build", "fail", "boom <x>"), ("qnx_boot", "skip", "later")])
            sys.path.insert(0, str(SCRIPTS))
            import phaseb as pb
            self.assertEqual(pb.junit_fails(d), {"qnx::qnx_build"})

    def test_Q3_sdp_package_is_links_and_build_only(self):
        d = self.q.sdp_package("x86_64")
        self.assertTrue((d / "host").is_symlink())
        self.assertEqual(os.readlink(d / "target"), "/opt/qnx800/target")
        b = (d / "BUILD.bazel").read_text()
        self.assertIn("x86_64-pc-nto-qnx8.0.0-ar", b)
        self.assertIn('name = "mkifs"', b)

    def test_Q4_harness_runs_qnx_in_full_checks_and_slot(self):
        src = (SCRIPTS / "harness.py").read_text()
        self.assertIn("qnx_check.run_all(a.feature, safe_clone(a.clone), h, out) or rc", src)
        sys.path.insert(0, str(SCRIPTS))
        import harness
        self.assertTrue(harness.is_heavy({"qnx_boot": {"build": "x"}}, "qnx"))
        self.assertFalse(harness.is_heavy({"qnx_boot": {"build": "x"}}, "check", quick=True))


class T_QnxNote(unittest.TestCase):
    """v0.25.1: builders of a QNX package get the exact QNX check command."""
    def test_N1_note(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertEqual(src.count("{qnx_note(r, p)}"), 3)
        with tempfile.TemporaryDirectory() as d:
            h = Path(d) / "h.yaml"
            h.write_text("qnx_build:\n  cmd: x\n")
            saved = (pb.harness_of, pb.clone_of)
            try:
                pb.harness_of, pb.clone_of = (lambda r, p: h), (lambda r, p: Path(d))
                class R:
                    feature = "f"
                self.assertIn("harness.py qnx --feature f", pb.qnx_note(R(), {}))
                h.write_text("test: {}\n")
                self.assertEqual(pb.qnx_note(R(), {}), "")
            finally:
                pb.harness_of, pb.clone_of = saved


class T_QnxOwn(unittest.TestCase):
    """v0.25.2: a failing QNX build/boot step is the package's own, never a foreign/known-red candidate."""
    def test_O1(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        self.assertTrue(pb.is_own("qnx::qnx_build", []))
        self.assertTrue(pb.is_own("qnx::qnx_boot", []))
        self.assertFalse(pb.is_own("tests.test_other::t1", ["tests/test_mine.py"]))


class T_ReopenLive(unittest.TestCase):
    """v0.25.3: reopen refuses while a Phase B run holds a live run.lock."""
    def test_R1(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        i = src.index('elif a.cmd == "reopen":')
        self.assertIn("refused: Phase B is running", src[i:i + 900])


class T_QnxArtifactOverwrite(unittest.TestCase):
    """v0.25.4: a read-only previous artifact is replaced, never a crash after a green build."""
    def test_A1(self):
        sys.path.insert(0, str(SCRIPTS))
        import qnx_check as q
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); out = d / "out"; out.mkdir(); arts = d / "arts"; arts.mkdir()
            (out / "b.tar").write_text("new"); (arts / "b.tar").write_text("old"); (arts / "b.tar").chmod(0o555)
            saved = (q.machine, q.sdp_package, q._run, q.artifacts_dir)
            try:
                q.machine = lambda: ((d, d), "")
                q.sdp_package = lambda arch: d
                q._run = lambda *a, **k: 0
                q.artifacts_dir = lambda f: arts
                st, msg = q.qnx_build("f", d, {"qnx_build": {"cmd": "true", "artifact": "x/b.tar"}}, out)
            finally:
                q.machine, q.sdp_package, q._run, q.artifacts_dir = saved
            self.assertEqual(st, "pass", msg)
            self.assertEqual((arts / "b.tar").read_text(), "new")


class T_StudioTryoutData(unittest.TestCase):
    """v0.25.5: a factory Studio run uses the try-out data folder and log, never the workspace's."""
    def test_S1(self):
        sys.path.insert(0, str(SCRIPTS))
        import studio_run as sr
        with tempfile.TemporaryDirectory() as d:
            saved = dict(os.environ)
            try:
                os.environ["NIVI_STUDIO_DATA_DIR"] = d + "/sd"; os.environ["NIVI_STUDIO_LOG"] = d + "/s.log"
                c = sr.cfg()
                self.assertEqual(str(c["data"]), d + "/sd"); self.assertEqual(str(c["log"]), d + "/s.log")
                sr.OVERRIDES["data_dir"] = "/explicit"
                self.assertNotEqual(str(sr.cfg()["data"]), d + "/sd")
            finally:
                sr.OVERRIDES.pop("data_dir", None); os.environ.clear(); os.environ.update(saved)
    def test_S2(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        with tempfile.TemporaryDirectory() as d:
            class R: root = d
            e = pb.platform_env(R())
            self.assertTrue(e["NIVI_STUDIO_DATA_DIR"].startswith(str(Path(d).resolve())))


class T_StudioWait(unittest.TestCase):
    """v0.25.6: the launcher waits for a fresh bootstrap.json and an open port, not a stale file."""
    def test_W1(self):
        src = (SCRIPTS / "studio_run.py").read_text()
        self.assertIn("st_mtime >= t0 - 1 and port_open", src)
        sys.path.insert(0, str(SCRIPTS))
        import studio_run as sr
        import socket
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0)); so.listen(1)
            self.assertTrue(sr.port_open(so.getsockname()[1]))
        self.assertFalse(sr.port_open(1))


class T_NoBench(unittest.TestCase):
    """v0.25.6: B13 without system-tests/compose.yaml runs its rows without a bench (no bring-up FAIL)."""
    def test_B1(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('bench = runnable and (sd / "compose.yaml").exists()', src)
        self.assertIn('if bench else subprocess.CompletedProcess', src)


class T_StudioOwnRun(unittest.TestCase):
    """v0.25.7: studio_run stops the Studio it started (one-use sign-in token)."""
    def test_O1(self):
        src = (SCRIPTS / "studio_run.py").read_text()
        self.assertIn("if started_here:", src)
        self.assertIn('launcher("stop")', src[src.index("if started_here:"):][:250])



class T_XdlDigest(unittest.TestCase):
    """v0.25.8: xdl_bridge deployment --digest ELEMENT=sha256:... pins a release-candidate digest; bad values refused."""
    def test_D1(self):
        src = (SCRIPTS / "xdl_bridge.py").read_text()
        self.assertIn('DIGESTS.get(r["element"], "") or r["artifact"]', src)
        r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "xdl_bridge.py"), "deployment", "x.md", "--name", "n",
                            "--out", "/tmp/nivi-none", "--digest", "score=sha256:nothex"], capture_output=True, text=True)
        self.assertIn("expected ELEMENT=sha256", r.stderr + r.stdout)


class T_RolesExist(unittest.TestCase):
    """v0.25.9 (REQ-002 B14: roles/sim-agent.md missing, crash at the first live run): every role phaseb calls exists."""
    def test_R1(self):
        import re as _re
        src = (SCRIPTS / "phaseb.py").read_text()
        roles = set(_re.findall(r'llm_c?\("([a-z-]+)"', src))
        missing = sorted(x for x in roles if not (SCRIPTS.parent / "roles" / f"{x}.md").exists())
        self.assertEqual(missing, [])


class T_BoardMapWithRunError(unittest.TestCase):
    """v0.25.10 (PO 2026-11-13: the factory map vanished from the Overview): a run's own `error` field (last crash) must
    not hide the map; only an API error without map data does."""
    def test_M1(self):
        src = (SCRIPTS / "nivi-board.py").read_text()
        self.assertIn("function fxdraw(){const F=FX;if(!F||(F.error&&!F.macro))return;", src)


class T_SimAgentPerms(unittest.TestCase):
    """v0.25.11: the sim agent may run liverun.py / uc_tools.py by the release path, the live path and via python3."""
    def test_P1(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        i = src.index("def _sim_plan(r):")
        body = src[i:i + 3000]
        self.assertIn('for d in (SCRIPTS, HOME / "scripts")', body)
        self.assertIn("Bash(python3 {d / t}:*)", body)
        self.assertIn("until it says VALIDATE PASS", body)


class T_PlanAgain(unittest.TestCase):
    """v0.25.12: a live-run plan that does not validate can be planned again (option + the decision is consumed)."""
    def test_A1(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn("[PLAN_AGAIN, \"Skip runtime tests (recorded as not run)\", \"Stop here\"]", src)
        self.assertIn('if r.st["decisions"].get("B14-live") == PLAN_AGAIN:', src)


class T_LiverunSysT(unittest.TestCase):
    """v0.25.13: liverun accepts UC §13 scenarios named SYS-T-nn (table rows / nivi-criteria), besides S<n> / ST-<n>."""
    def test_L1(self):
        src = (SCRIPTS / "liverun.py").read_text()
        self.assertIn('re.findall(r"^\\|\\s*(SYS-T-\\d+)\\s*\\|", sec13, re.M)', src)
        self.assertIn('re.match(r"(SYS-T-\\d+|S\\d+[a-z]?|ST-\\d+)", str(sid))', src)


class T_DeliveryForkOf(unittest.TestCase):
    """v0.25.14: the delivery finds the fork point of nivi/<feature> when the base exists only as origin/<base>,
    not at all (forked from main), or the repo is new (no origin)."""
    def g(self, d, *a):
        return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()

    def test_F1(self):
        sys.path.insert(0, str(SCRIPTS))
        import delivery
        with tempfile.TemporaryDirectory() as t:
            up = Path(t) / "up"
            up.mkdir()
            self.g(up, "init", "-q", "-b", "main")
            self.g(up, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "a")
            self.g(up, "checkout", "-q", "-b", "dev/base")
            self.g(up, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b")
            base_sha = self.g(up, "rev-parse", "HEAD")
            cl = Path(t) / "cl"
            subprocess.run(["git", "clone", "-q", "-b", "main", str(up), str(cl)], check=True)
            self.g(cl, "checkout", "-q", "-b", "nivi/x", "origin/dev/base")      # base only as origin/dev/base
            self.g(cl, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "c")
            self.assertEqual(delivery.fork_of(cl, "nivi/x", "dev/base"), base_sha)
            self.g(cl, "reflog", "expire", "--expire=now", "--all")                  # no reflog: origin/<base>
            self.assertEqual(delivery.fork_of(cl, "nivi/x", "dev/base"), base_sha)
            new = Path(t) / "new"                                                    # new repo, no origin
            new.mkdir()
            self.g(new, "init", "-q", "-b", "main")
            self.g(new, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "po")
            root = self.g(new, "rev-parse", "HEAD")
            self.g(new, "checkout", "-q", "-b", "nivi/x")
            self.g(new, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "team")
            self.assertEqual(delivery.fork_of(new, "nivi/x", "dev/base"), root)


class T_RcdeploySkipsRc(unittest.TestCase):
    """v0.25.15: rcdeploy apply leaves out a repo already at the release candidate (deploy.sh would refuse it as
    'already applied'), besides the repos outside ~/autoverse."""
    def test_R1(self):
        src = (SCRIPTS / "rcdeploy.py").read_text()
        self.assertIn('if v.get("state") == "rc" for a in ("--skip", v.get("target", k))]', src)


class T_NewXverseOnly(unittest.TestCase):
    """v0.26.0 (P-003, constitution v1.12): the factory works on the new X-Verse workspace only; ~/autoverse is never
    a default, a fallback, a base branch or a deploy target."""
    def g(self, d, *a):
        return subprocess.run(["git", "-C", str(d), *a], check=True, capture_output=True, text=True).stdout.strip()

    def ci(self, d, msg):
        self.g(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", msg)

    def test_N1_defaults(self):
        import yaml
        cfg = yaml.safe_load((LIVE / "config.yaml").read_text())
        self.assertEqual(cfg["paths"]["autoverse"], "~/xverse-ws/autoverse")
        self.assertEqual(cfg["base_branch"], "HEAD")
        self.assertIn("local-*.patch", cfg["vnext"]["local_patches"])
        np = (SCRIPTS / "nivi_paths.py").read_text()
        self.assertIn('for c in (_vnext_ws() / "autoverse",):', np)          # ~/autoverse is no fallback
        self.assertIn("DEPLOY_ROOT = VNEXT_WS", np)
        self.assertIn('"source": s_.get("source") or "vnext", "budget_m"', (SCRIPTS / "phaseb.py").read_text())
        self.assertIn("SOURCE=vnext", (SCRIPTS / "tryout-create.sh").read_text())
        for f in ("phaseb.py", "signal_catalog.py", "delivery.py", "tryout-create.sh", "tryout-import.sh"):
            self.assertNotIn("sdv-hackathon", (SCRIPTS / f).read_text(), f)
        con = (LIVE / "constitution.md").read_text()
        self.assertIn("0. **The factory's X-Verse is the new X-Verse**", con)
        self.assertIn("for deploy-to-test only\n   (v1.12)", con)

    def test_N2_targets(self):
        sys.path.insert(0, str(SCRIPTS))
        import delivery
        self.assertEqual(delivery.target_of("bridges/carla"), "autoverse/bridges/carla")
        self.assertEqual(delivery.target_of("autoverse-root"), "autoverse")
        self.assertEqual(delivery.target_of("xverse-studio"), "xverse-studio")
        self.assertIn('"deploy_root": str(nivi_paths.DEPLOY_ROOT)', (SCRIPTS / "delivery.py").read_text())
        dep = (LIVE / "templates" / "delivery" / "deploy.sh").read_text()
        self.assertIn("s/^deploy_root: *//p", dep)
        self.assertIn("start the run in Studio", dep)

    def test_N3_fork_head_base(self):
        """base HEAD (the installed pin) never resolves to the clone's own tip."""
        sys.path.insert(0, str(SCRIPTS))
        import delivery
        with tempfile.TemporaryDirectory() as t:
            r = Path(t) / "r"
            r.mkdir()
            self.g(r, "init", "-q", "-b", "main")
            (r / "f").write_text("a\n")
            self.g(r, "add", "f")
            self.ci(r, "pin")
            pin = self.g(r, "rev-parse", "HEAD")
            self.g(r, "checkout", "-q", "-b", "nivi/x")
            (r / "f").write_text("b\n")
            self.ci(r, "team")
            self.assertEqual(delivery.fork_of(r, "nivi/x", "HEAD"), pin)
            self.g(r, "reflog", "expire", "--expire=now", "--all")
            with self.assertRaises(RuntimeError):                   # no reflog, no branch: say so, never guess HEAD
                delivery.fork_of(r, "nivi/x", "HEAD")

    def test_N4_target_dir_and_local_patches(self):
        sys.path.insert(0, str(SCRIPTS))
        import rcdeploy
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t)
            repo = ws / "autoverse" / "bridges" / "carla"
            repo.mkdir(parents=True)
            self.g(repo, "init", "-q", "-b", "main")
            (repo / "v.py").write_text("tick(60)\n")
            (repo / "other.py").write_text("x\n")
            self.g(repo, "add", ".")
            self.ci(repo, "pin")
            (repo / "v.py").write_text("tick(20)\n")                 # the PO's local fix, kept as a patch file
            (ws / "local-vehicle-20-ticks.patch").write_text(self.g(repo, "diff") + "\n")
            (ws / "unrelated.patch").write_text(self.g(repo, "diff") + "\n")   # not listed in local_patches
            man = {"deploy_root": str(ws)}
            m = {"target": "autoverse/bridges/carla"}
            self.assertEqual(rcdeploy.target_dir(man, m), repo)
            self.assertEqual(rcdeploy.target_dir({}, {"target": "bridges/carla"}), rcdeploy.AUTOVERSE / "bridges/carla")
            old = rcdeploy.CFG.get("vnext")
            rcdeploy.CFG["vnext"] = {"local_patches": ["local-*.patch"]}
            try:
                hit = rcdeploy.local_patches(man, {"bridges/carla": (repo, ["v.py", "other.py"])})
                self.assertEqual([(Path(x["patch"]).name, x["files"]) for x in hit],
                                 [("local-vehicle-20-ticks.patch", ["v.py"])])
                self.assertEqual(rcdeploy.local_patches(man, {"bridges/carla": (repo, ["other.py"])}), [])
                self.assertEqual(rcdeploy.local_patches({}, {"bridges/carla": (repo, ["v.py"])}), [])   # legacy manifest
                feat = "nivi-test-" + Path(t).name
                rcdeploy.HOME_SAVE = rcdeploy.HOME
                rcdeploy.HOME = ws / "fhome"
                done = rcdeploy.take_off_local(feat, hit, "PO (test)")
                self.assertEqual((repo / "v.py").read_text(), "tick(60)\n")    # off for the run
                rcdeploy.put_back_local(feat)
                self.assertEqual((repo / "v.py").read_text(), "tick(20)\n")    # back after the undo
                self.assertTrue(done)
                self.assertIn("took off the PO's local patch", (ws / "fhome/patches" / feat / "APPLIED").read_text())
            finally:
                rcdeploy.HOME = getattr(rcdeploy, "HOME_SAVE", rcdeploy.HOME)
                if old is None:
                    rcdeploy.CFG.pop("vnext", None)
                else:
                    rcdeploy.CFG["vnext"] = old

    def test_N5_recipes(self):
        sys.path.insert(0, str(SCRIPTS))
        import rcdeploy
        r = rcdeploy.recipes()["score-adas"]
        self.assertIn(f"{rcdeploy.SCRIPTS}/devcontainer-for.sh {rcdeploy.AUTOVERSE}/vecu/s-core", r[0])
        self.assertIn("[ -d score/aeb ]", r[0])
        self.assertNotIn("awk '/vsc-s-core/", " ".join(r))
        self.assertTrue(os.access(SCRIPTS / "devcontainer-for.sh", os.X_OK))


class T_ErrorClearedOnRun(unittest.TestCase):
    """v0.26.1: a new Phase B run moves the old error to last_error, so the board shows the real current step."""
    def test_E1(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        i = src.index("def run(req, until=None):")
        body = src[i:i + 1500]
        self.assertIn('r.st["last_error"] = r.st.pop("error")', body)
        self.assertLess(body.index('lock.write_text(str(os.getpid()))'), body.index('r.st.pop("error")'))


class T_BoardStaleError(unittest.TestCase):
    """v0.26.1: the board hides a run error once a later run started (events.log 'FACTORY exec' / '== step')."""
    def test_S1(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("nb", SCRIPTS / "nivi-board.py")
        src = (SCRIPTS / "nivi-board.py").read_text()
        ns = {}
        i = src.index("def current_error(st, ws):")
        exec("from pathlib import Path\n" + src[i:src.index("def overview(", i)], ns)
        ce = ns["current_error"]
        with tempfile.TemporaryDirectory() as t:
            ws = Path(t)
            (ws / ".phaseb").mkdir()
            st = {"error": {"at": "2026-11-13T15:57:28+00:00", "message": "boom"}}
            (ws / ".phaseb/events.log").write_text("2026-11-13T15:57:28+00:00 ERROR: boom\n")
            self.assertEqual(ce(st, ws)["message"], "boom")                     # still the newest thing
            with (ws / ".phaseb/events.log").open("a") as f:
                f.write("2026-11-13T16:10:00+00:00 FACTORY exec release 0.25.9 (x)\n")
            self.assertIsNone(ce(st, ws))                                          # a later run went on
            self.assertIsNone(ce({}, ws))


class T_RcdeployRemeasure(unittest.TestCase):
    """v0.26.3: after undoing older deliveries, rcdeploy measures the repo states again before choosing what to skip."""
    def test_M1(self):
        src = (SCRIPTS / "rcdeploy.py").read_text()
        i = src.index("def apply(r, by, manual=()):")
        body = src[i:src.index("def _local_file", i)]
        self.assertLess(body.index("again = plan(r, rebuild=False)"), body.index('if v.get("state") == "rc"'))
        self.assertLess(body.index('again["local_patches"]'), body.index("off = take_off_local("))


class T_RcdeploySkipByTarget(unittest.TestCase):
    """v0.26.4: --skip names the deploy target (autoverse/<repo>), the column deploy.sh matches; the repo name missed."""
    def test_T1(self):
        src = (SCRIPTS / "rcdeploy.py").read_text()
        self.assertIn('("--skip", v.get("target", k))]   # never deployed', src)
        self.assertIn('if v.get("state") == "rc" for a in ("--skip", v.get("target", k))]', src)
        self.assertIn('"installed": inst, "target": m["target"]}', src)


class T_RequirementGap(unittest.TestCase):
    """v0.27 (P-004, REQ-002 PR-007, PO 2026-11-14 "implement them, as fluid as possible"): a missing SWR goes to the
    fast lane, never to a builder that can only answer "blocked"."""
    def _pb(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        return pb

    def test_R1_review_rows_route_missing_swr_to_requirement(self):
        pb = self._pb()
        real = ("| R1-01 | major | tests | `tests/` (none) | Check 6 and check 8 (wiring) | No test covers it | add |\n"
                "| R1-02 | major | code | `execution.py:55-71` | Check 1 (trace to an SWR) | No SWR in the index covers it | add SWR |\n"
                "| R1-03 | minor | code | x | c | SWR-45 fine | |")
        self.assertEqual(pb.major_targets(real), {"requirement", "tests"})
        self.assertEqual(pb.major_targets("| A | major | requirement | f | 1 | x | y |"), {"requirement"})
        self.assertEqual(pb.major_targets("- F1 major, target: requirements: no SWR"), {"requirement"})
        self.assertEqual(pb.major_targets("| A | major | code | f | 3 | wrong refusal of SWR-45 | x |"), {"code"})
        self.assertEqual(pb.major_targets("| A | major | tests | f | 6 | test maps to no SWR | x |"), {"tests"})

    def test_R2_builder_report_requirement_gap(self):
        pb = self._pb()
        self.assertTrue(pb.REQ_GAP_RE.search("No new input since the last attempt: tests are still frozen at 26047aef "
                                             "and the TRS has no bridge SWR."))
        self.assertFalse(pb.REQ_GAP_RE.search("Fixed the SWR-45 refusal; no SWR-46 change needed"))
        self.assertEqual(pb.REQ_GAP_OPTS[0].split(":")[0], "Fast lane")       # the decision handler keys on it
        self.assertFalse(pb.REQ_GAP_OPTS[0].startswith(("Accept", "Skip", "Stop")))   # the autonomous policy may take it

    def test_R3_reopen_phase_guard(self):
        pb = self._pb()
        self.assertEqual(pb.reopen_phase("- Lane: fast · Package: x")[:2], ("tests", True))
        self.assertEqual(pb.reopen_phase("# PR\nNew behaviour: no\n"), ("build", False, None))
        ph, fast, why = pb.reopen_phase("# PR-007\n- New behaviour: yes\n")
        self.assertTrue(why and "fast lane" in why)
        self.assertIsNone(pb.reopen_phase("New behaviour: yes", "tests")[2])

    def test_R4_spec_state_commit_is_the_fast_lane_base(self):
        pb = self._pb()
        import fastlane
        d = Path(tempfile.mkdtemp())
        try:
            repo, ws = d / "specs", d / "specs" / "001-x"
            (ws / "10-teams" / "e" / "a").mkdir(parents=True)
            (ws / "10-teams" / "e" / "b").mkdir(parents=True)
            (ws / "UC-001-x.md").write_text("uc\n")
            run = lambda *a: subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                            capture_output=True, text=True, check=True)
            run("init", "-q")
            run("add", "-A"); run("commit", "-qm", "H1"); run("tag", "BL-REQ-UC-001-v1.0")
            # Phase B output after H1 (architecture + 2 TRSs), then a stop at a human node
            (ws / "10-teams" / "packages.yaml").write_text(yaml.safe_dump({"packages": [
                {"key": "e/a", "trs": "10-teams/e/a/TRS-e-a.md"}, {"key": "e/b", "trs": "10-teams/e/b/TRS-e-b.md"}]}))
            (ws / "10-teams" / "e" / "a" / "TRS-e-a.md").write_text("a\n")
            (ws / "10-teams" / "e" / "b" / "TRS-e-b.md").write_text("b\n")
            (ws / ".phaseb").mkdir()
            (ws / ".phaseb" / "state.yaml").write_text(yaml.safe_dump({"packages": {"e/a": {"phase": "build", "head": "abc"}}}))

            class R:
                req = "REQ-X"
            r = R(); r.ws = ws
            self.assertTrue(pb.commit_spec_state(r, "stop at crew:e/a"))
            self.assertIsNone(pb.commit_spec_state(r, "again"))                     # nothing new: no commit
            # the CR edits one TRS: one package, the reopened package counts as built
            (ws / "10-teams" / "e" / "a" / "TRS-e-a.md").write_text("a\n#### SWR-09 new\n")
            (ws / "changes").mkdir(); (ws / "changes" / "CR-001.md").write_text("- Lane: fast\n")
            home = d / "home"; (home / "requests" / "REQ-X").mkdir(parents=True)
            (home / "requests" / "REQ-X" / "state.yaml").write_text(yaml.safe_dump({"workspace": str(ws)}))
            saved = fastlane.HOME, fastlane.uc_tools.lint, fastlane.uc_tools.parse
            try:
                fastlane.HOME = home
                fastlane.uc_tools.lint = lambda doc: []
                fastlane.uc_tools.parse = lambda p: None
                why, key = fastlane.check("REQ-X", "changes/CR-001.md")
            finally:
                fastlane.HOME, fastlane.uc_tools.lint, fastlane.uc_tools.parse = saved
            self.assertEqual((why, key), ([], "e/a"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_R5_phaseb_wiring(self):
        src = (SCRIPTS / "phaseb.py").read_text()
        self.assertIn('if d and ps.get("req_gap"):', src)                 # node answer handled before the builder
        self.assertIn('commit_spec_state(r, f"stop at {h.node}")', src)   # base for every fast lane
        self.assertIn("elif idle:", src)                                  # blocked with no change: no harness run
        self.assertIn('"req_gap", "req_gap_waived"', src)                 # a reopen clears the gap state

    def test_R6_stale_lock_does_not_block_the_pin(self):
        pb = self._pb()
        with tempfile.TemporaryDirectory() as d:
            lk = Path(d) / "run.lock"
            self.assertFalse(pb.lock_alive(lk))
            lk.write_text("999999999")
            self.assertFalse(pb.lock_alive(lk))
            lk.write_text(str(os.getpid()))         # v0.27.1: a live pid that is not a Phase B run
            self.assertFalse(pb.lock_alive(lk))
            fake = fake_phaseb_run()
            try:
                lk.write_text(str(fake.pid))
                self.assertTrue(pb.lock_alive(lk))
            finally:
                fake.kill()
                fake.wait()


class T_AuditCrew(unittest.TestCase):
    """v0.27.1 (audit 2026-11-14, section B, per-package crew): loops, lost work, wrong routing inside `_crew`."""
    ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}

    def setUp(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        self.pb, self.d = pb, Path(tempfile.mkdtemp())
        self.saved = {n: getattr(pb, n) for n in ("sh", "next_swr", "check_architecture", "harness_of", "advise")}

    def tearDown(self):
        for n, v in self.saved.items():
            setattr(self.pb, n, v)
        shutil.rmtree(self.d, ignore_errors=True)

    def _git(self, repo, *a):
        p = sh("git", "-C", repo, *a, env=self.ENV)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def _repo(self, name="repo"):
        d = self.d / name
        sh("git", "init", "-q", "-b", "main", d, env=self.ENV)
        (d / "src").mkdir()
        (d / "src" / "a.py").write_text("a = 1\n")
        self._git(d, "add", "-A")
        self._git(d, "commit", "-qm", "base")
        return d

    def _r(self, **kw):
        class R:
            def __init__(s):
                s.st, s.lines = {"decisions": {}, "packages": {}}, []

            def save(s):
                pass

            def log(s, m):
                s.lines.append(m)
        r = R()
        for k_, v in kw.items():
            setattr(r, k_, v)
        return r

    def _crew_src(self):
        f = funcs()["_crew"]
        return ast.get_source_segment(SRC, f)

    def test_A02_no_change_after_reject_counts_and_asks(self):
        """#2: 'done' on the tree already reviewed / checked: no harness, attempt counted, 2nd time a Human node."""
        pb, c = self.pb, self._repo()
        fp = pb.tree_fp(c)
        self.assertEqual(fp, pb.tree_fp(c))
        body = self._crew_src()
        self.assertIn("elif stale:", body)
        self.assertIn('post_fp == ps.get("reviewed_fp") and ps.get("last_verdict") in ("REJECT", "RETURN")', body)
        self.assertIn('if ps["nochange"] >= 2:', body)
        self.assertIn('ps["reviewed_fp"] = tree_fp(c)', body)
        self.assertIn('ps["checked_fp"] = tree_fp(c)', body)
        self.assertIn("if not stands:", body)                 # a verdict that only stands: no fresh attempts
        # the stale branch comes before the harness run
        self.assertLess(body.index("elif stale:"), body.index('t = sh(harness_cmd(r, p, out))\n                    env'))

    def test_A03_requirement_gap_regex_and_builder_order(self):
        pb = self.pb
        for x in ("| R1-02 | major | code | x | Check 1 (trace to an SWR) | No SWR in the index covers it | add |",
                  "tests are frozen and the TRS has no bridge SWR.", "there is no SWR to trace to"):
            self.assertTrue(pb.REQ_GAP_RE.search(x), x)
        for x in ("no requirement violation, but off-by-one", "I need the tests changed; no new SWR needed",
                  "no new SWR is required", "no requirement issues"):
            self.assertFalse(pb.REQ_GAP_RE.search(x), x)
        self.assertEqual(pb.major_targets("| A | major | code | f | 1 | no requirement violation, but off-by-one | x |"),
                         {"code"})
        body = self._crew_src()
        self.assertIn('not on_tests and not ps.get("req_gap_waived")', body)
        self.assertLess(body.index("on_tests = res"), body.index("REQ_GAP_RE.search("))

    def test_A04_net_fail_only_in_build_output(self):
        pb = self.pb
        out = self.d / "red"
        _junit(out, ["tests.t::test_connect_timeout"])
        self.assertEqual(pb.net_failure("test x: FAIL\nConnection refused in test_connect_timeout", out), "")
        out2 = self.d / "red2"
        out2.mkdir()
        self.assertEqual(pb.net_failure("build img: ok\ntest x: FAIL {}\nE ConnectionError: Connection refused", out2), "")
        (out2 / "build.log").write_text("Step 3/9\ncurl: (6) Could not resolve host: pypi.org\n")
        self.assertIn("Could not resolve host", pb.net_failure("build img: FAILED", out2))
        self.assertNotIn("NET_FAIL.search(nobuild", self._crew_src())

    def test_A09_builder_cannot_change_harness_trs_tests_yaml(self):
        pb = self.pb
        ws = self.d / "ws"
        tdir = ws / "10-teams" / "e" / "t"
        tdir.mkdir(parents=True)
        h, trs, ty = tdir / "harness.yaml", tdir / "TRS-e-t.md", tdir / "tests.yaml"
        h.write_text("image: x\n"); trs.write_text("#### SWR-01\n"); ty.write_text("- name: t\n")
        r, p = self._r(ws=ws), {"trs": "10-teams/e/t/TRS-e-t.md"}
        snap = pb.snap_files(pb.guarded_spec_files(r, p, h, tdir))
        h.write_text("image: x\nknown_red: [my_red_test]\n"); ty.unlink(); (tdir / "known-red.md").write_text("x")
        (tdir / "handoff.md").write_text("notes")
        self.assertEqual(sorted(pb.restore_files(snap)), ["harness.yaml", "known-red.md", "tests.yaml"])
        self.assertNotIn("known_red", h.read_text())
        self.assertTrue(ty.exists() and not (tdir / "known-red.md").exists() and (tdir / "handoff.md").exists())
        self.assertNotIn(trs, pb.guarded_spec_files(r, p, h, tdir, allow=[trs]))     # the TRS writer's own file
        self.assertIn("spec_changed = restore_files(guard)", self._crew_src())

    def test_A11_dirty_tree_parked_per_package(self):
        pb, c = self.pb, self._repo("clones/repo")
        (c / "src" / "a.py").write_text("a = 2\n")
        (c / "src" / "new.py").write_text("n = 1\n")
        r, p = self._r(root=self.d / "clones"), {"key": "e/A", "repo": "repo"}
        ref = pb.park_wip(r, p)
        self.assertTrue(ref.startswith("refs/nivi-wip/park-e-A"))
        self.assertEqual(r.st["packages"]["e/A"]["parked_wip"], ref)
        self.assertEqual(pb.changed_files(c, "HEAD"), [])                # the next team starts clean
        self.assertIsNone(pb.park_wip(r, {"key": "e/B", "repo": "repo"}))
        pb.wip_restore(c, ref)
        self.assertEqual(pb.changed_files(c, "HEAD"), ["src/a.py", "src/new.py"])
        self.assertIn('if (pref := ps.get("parked_wip")):', self._crew_src())
        self.assertIn("park_wip(r, p)", ast.get_source_segment(SRC, funcs()["crew"]))

    def test_A14_fastlane_failure_leaves_nothing_behind(self):
        pb = self.pb
        ws = self.d / "ws"
        tdir = ws / "10-teams" / "e" / "t"
        tdir.mkdir(parents=True)
        trs = tdir / "TRS-e-t.md"
        trs.write_text("#### SWR-01 old\n")
        (tdir / "tests.yaml").write_text("- name: t\n")
        pb.next_swr = lambda r: 2
        pb.harness_of = lambda r, p: None
        pb.check_architecture = lambda r: ["old error"]            # errors before the session do not count
        pb.sh = lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "")   # TRS lint red
        seen = {}

        def llm_c(role, tier, tc, prompt, **k):
            seen["cr"] = next((ws / "changes").glob("CR-*.md")).read_text()
            trs.write_text("#### SWR-01 old\n#### SWR-02 half\n")
            (tdir / "tests.yaml").write_text("changed\n")
            return {"status": "done"}
        r = self._r(ws=ws, req="REQ-X", feature="f")
        r.llm_c = llm_c
        ps, gap = {}, {"source": "code review", "ref": "rev.md"}
        with self.assertRaises(pb.Human) as h:
            pb.trs_fastlane(r, {"key": "e/t", "ecu": "e", "team": "t", "trs": "10-teams/e/t/TRS-e-t.md"}, self.d, tdir, ps, gap, "crew:e/t",
                            decision="Fast lane: the TRS writer adds the SWR, then the test writer (Recommended)")
        self.assertIn("Fast lane: the TRS writer adds", seen["cr"])        # the real decision text
        self.assertEqual(trs.read_text(), "#### SWR-01 old\n")              # no partial SWRs
        self.assertEqual(list((ws / "changes").glob("CR-*.md")), [])        # no orphan CR file
        self.assertEqual((tdir / "tests.yaml").read_text(), "- name: t\n")
        self.assertIn("tests.yaml changed", h.exception.question)
        self.assertNotIn("check-arch", h.exception.question)
        self.assertEqual(ps["req_gap"], gap)
        body = self._crew_src()
        self.assertIn('gap = ps["req_gap"]', body)
        self.assertNotIn('gap = ps.pop("req_gap")', body)
        self.assertIn("more_reviews(ps)\n                ps[\"feedback\"] = f\"fix the code findings", body)
        # no dead "Back to the test writer" on a requirement-gap node
        pb.advise = lambda *a: None
        r.dir, r.st["packages"] = self.d, {"e/t": {"phase": "review"}}
        pb.post_team_question(r, pb.Human("crew:e/t", "gap", list(pb.REQ_GAP_OPTS)), {"key": "e/t"})
        self.assertNotIn(pb.BACK_TO_TESTS, r.st["team_questions"]["crew:e/t"]["options"])

    def test_A15_wip_restore_keeps_ref_on_failed_apply(self):
        pb, c = self.pb, self._repo()
        (c / "src" / "a.py").write_text("a = 2\n")
        ref = pb.wip_save(c, "builder x 1")
        (c / "src" / "a.py").write_text("a = 3\n")                       # a conflicting local change
        out = pb.wip_restore(c, ref)
        self.assertTrue(out.startswith("FAILED"))
        self.assertIn(ref, self._git(c, "for-each-ref", "refs/nivi-wip"))
        self.assertNotIn('"reset", "--hard", "HEAD~1"', self._crew_src())

    def test_A20_environment_failure_is_no_builder_attempt(self):
        pb = self.pb
        out = self.d / "b1"
        out.mkdir()
        self.assertIn("no test result", pb.env_failure("docker: Error response from daemon", out))
        (out / "build.log").write_text("src/a.cpp:3: error: expected ';'\n")
        self.assertEqual(pb.env_failure("build x: FAILED", out), "")       # a compile error is the builder's
        out2 = self.d / "b2"
        out2.mkdir()
        (out2 / "summary.json").write_text('{"exit": 1, "tests": 4}')
        self.assertEqual(pb.env_failure("test x: FAIL", out2), "")         # tests ran (harness without junit)
        body = self._crew_src()
        self.assertIn('["Retry the check (no builder session)", "Give the builder 3 more Opus attempts"', body)
        self.assertIn('ps["recheck_only"] = True', body)
        # no junit: foreign triage leaves it to the builder, the circle check sees the same build errors twice
        r = self._r()
        self.assertEqual(pb.foreign_triage(r, {"key": "x/S"}, None, {}, None, {}, out, 1, "crew:x/S"), (1, ""))
        ps = {}
        pb.circle_check(r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")
        (out / "build.log").write_text("src/a.cpp:4: error: expected ';'\n")     # same error, other line
        with self.assertRaises(pb.Human) as h:
            pb.circle_check(r, {"key": "x/S"}, None, {}, ps, out, 1, "crew:x/S")
        self.assertIn("same build / load errors", h.exception.question)

    def test_A21_mixed_majors_tests_first_then_builder(self):
        body = self._crew_src()
        self.assertIn('mixed = roles == ["test-writer", "builder"]', body)   # audit wiring: capabilities.fixers
        self.assertIn('ps["mixed_code"] = str(rev)', body)
        self.assertLess(body.index("if mixed:"), body.index('if roles == ["test-writer"]:'))
        self.assertIn('elif (mixed := ps.pop("mixed_code", None)):', body)     # CR re-entry -> builder, not review
        self.assertLess(body.index('elif (mixed := ps.pop("mixed_code", None)):'), body.index("elif rc3 == 0:"))

    def test_A25_own_tests_since_the_package_base(self):
        pb, c = self.pb, self._repo("clones/repo")
        bl = self._git(c, "rev-parse", "HEAD")
        self._git(c, "checkout", "-qb", "nivi/f")
        (c / "tests").mkdir()
        (c / "tests" / "test_other_team.py").write_text("x\n")
        self._git(c, "add", "-A"); self._git(c, "commit", "-qm", "feat(other): integrated")
        self._git(c, "checkout", "-qb", "nivi/f--e--t")
        (c / "tests" / "test_mine.py").write_text("x\n")
        self._git(c, "add", "-A"); self._git(c, "commit", "-qm", "test(t): mine")
        r = self._r(feature="f")
        r.st["runs"] = {"baseline": {"repo": {"sha": bl}}}
        self.assertEqual(pb.own_test_files(r, {"repo": "repo"}, c, {"test_paths": ["tests/"]}), {"tests/test_mine.py"})
        # return_to_tests: only this team's feat commits since its own base set cr_reopen
        tdir = self.d / "tdir"; tdir.mkdir()
        ps = {}
        pb.return_to_tests(r, {"key": "e/t", "repo": "repo", "team": "t"}, c, tdir, ps, "why")
        self.assertNotIn("cr_reopen", ps)
        (c / "src" / "a.py").write_text("a = 5\n")
        self._git(c, "commit", "-qam", "feat(t): impl")
        pb.return_to_tests(r, {"key": "e/t", "repo": "repo", "team": "t"}, c, tdir, ps, "why")
        self.assertTrue(ps["cr_reopen"])
        self.assertIn('"--base", pbase', self._crew_src())

    def test_A30_crew_extras(self):
        pb, c = self.pb, self._repo()
        # idle: a rewrite of an already changed file is progress (was: same file names = idle)
        (c / "src" / "a.py").write_text("a = 2\n")
        fp1 = pb.tree_fp(c)
        (c / "src" / "a.py").write_text("a = 3\n")
        self.assertNotEqual(fp1, pb.tree_fp(c))
        # files outside the owned paths are reverted (tracked restored, new removed)
        (c / "other.txt").write_text("x\n")
        pb.revert_paths(c, "HEAD", ["src/a.py", "other.txt"])
        self.assertEqual(pb.changed_files(c, "HEAD"), [])
        # reopen clears the stale per-package state
        ps = {k_: 1 for k_ in ("review_bonus", "builder_wip", "needs_paths", "testlint_head", "tr_source", "tr_why",
                               "fail_sig", "fail_ids", "fail_repeats", "foreign_fails")}
        pb.reset_package(ps, phase="build")
        self.assertEqual(set(ps), set(pb.PACKAGE_COUNTERS) | {"phase"})
        body = self._crew_src()
        self.assertIn('add_owned_paths(r, p, ps.pop("needs_paths"))', body)
        self.assertIn('(["Add these paths to the package\'s owned paths"] if need else', body)
        self.assertIn('ps["tr_source"], ps["tr_why"] = "builder", str(res.get("summary"))[:1500]', body)
        self.assertIn("the builder found them defective: {tr_why or ps.get('feedback')}", body)
        self.assertIn('ps["tests_round"] = 0         # v0.27.1 (audit extras)', body)
        acc = body[body.index('if d and d.startswith("Accept"):'):][:1500]
        self.assertIn('ps.pop("cr_reopen", None)', acc)
        self.assertIn('take_builder_wip(r, c, ps, k)', acc)   # audit review #9: pops only on a successful apply
        self.assertIn("pre_fp = tree_fp(c)", body)


class T_Watchdog(unittest.TestCase):     # audit 2026-11-14: external watchdog, progress fingerprint, capabilities
    FX = Path(__file__).resolve().parent / "fixtures"

    def _w(self):
        import nivi_watchdog
        return nivi_watchdog

    @staticmethod
    def _t(s):
        import datetime as dt
        return dt.datetime.fromisoformat(s)

    def _kinds(self, al, open_only=True):
        return {(a["kind"], a["package"]) for a in al if not (open_only and a["resolved"])}

    def test_W1_pr007_blocked_twice_and_rechecked(self):
        """REQ-002 PR-007 (02:36-04:25): builder blocked twice 'No new input', full check again on the same tree."""
        w = self._w()
        lines = (self.FX / "events-pr007.log").read_text().splitlines()
        pre = "\n".join(ln for ln in lines if "REOPEN" not in ln and "04:25:1" not in ln)
        al = w.analyze(pre, now=self._t("2026-11-14T04:20:00+00:00"), lock="alive", lim={})
        ks = self._kinds(al)
        self.assertIn(("REPEAT", "xverse-studio/XV-STUDIO"), ks)
        self.assertIn(("CHECKS-NO-PROGRESS", "xverse-studio/XV-STUDIO"), ks)
        rep = next(a for a in al if a["kind"] == "REPEAT")
        self.assertTrue(rep["evidence"][0].startswith("2026-11-14T02:48:28") and "03:15:32" in rep["evidence"][1])
        self.assertNotIn("STALL", {a["kind"] for a in al})
        # the REOPEN at 04:25 (CR-002, new input) resolves them
        al2 = w.analyze("\n".join(lines), now=self._t("2026-11-14T04:30:00+00:00"), lock="alive", lim={})
        self.assertEqual(self._kinds(al2), set())
        self.assertTrue(any(a["kind"] == "REPEAT" and a["resolved"] for a in al2))

    def test_W2_req001_b2_s051_stall_and_dead(self):
        """REQ-001 B2 s051 (11-04 00:08 -> 11-05 21:35, ~45 h without an event)."""
        w = self._w()
        txt = (self.FX / "events-req001-stall.log").read_text()
        al = w.analyze(txt, now=self._t("2026-11-04T01:30:00+00:00"), lock="alive", lim={})
        st = [a for a in al if a["kind"] == "STALL"]
        self.assertEqual(len(st), 1)
        self.assertIn("sw-architect", st[0]["action"])
        self.assertTrue(any("LLM 051 sw-architect (opus)" in e for e in st[0]["evidence"]))
        late = w.analyze(txt, now=self._t("2026-11-05T21:00:00+00:00"), lock="alive", lim={})
        self.assertEqual([a["severity"] for a in late if a["kind"] == "STALL"], ["critical"])
        dead = w.analyze(txt, now=self._t("2026-11-04T00:20:00+00:00"), lock="dead", lim={})
        self.assertEqual([a["kind"] for a in dead], ["DEAD"])
        # inside the session cap (60 min without a configured per-role cap): no alert yet
        self.assertEqual(w.analyze(txt, now=self._t("2026-11-04T00:50:00+00:00"), lock="alive", lim={}), [])
        # a configured cap: llm_timeout_min 45 + 15 grace = 60; a role cap of 120 keeps it quiet at 82 min
        lim = {"llm_timeout_min_by_role": {"sw-architect": 120}}
        self.assertEqual(w.analyze(txt, now=self._t("2026-11-04T01:30:00+00:00"), lock="alive", lim=lim), [])

    def test_W3_healthy_stretch_raises_nothing(self):
        """REQ-001 11-02 21:54-22:27: crews -> C7 -> B11 PASS -> B13 PASS: no alert, also 30 min into the next step."""
        w = self._w()
        txt = (self.FX / "events-req001-healthy.log").read_text()
        for now in ("2026-11-02T22:27:30+00:00", "2026-11-02T22:57:00+00:00"):
            self.assertEqual(w.analyze(txt, now=self._t(now), lock="alive", lim={}), [], now)
        self.assertEqual(w.analyze(txt, now=self._t("2026-11-02T22:28:00+00:00"), lock=None, lim={}), [])

    def test_W4_similar_summaries_and_parked_question(self):
        w = self._w()
        txt = "\n".join([
            "2026-11-14T01:00:00+00:00 LLM 010 code-reviewer (sonnet) a/P attempt 1",
            "2026-11-14T01:05:00+00:00 LLM 010 code-reviewer -> RETURN [9 turns]: REJECT: F1 missing test for SWR-12 in api.py:40",
            "2026-11-14T01:06:00+00:00 LLM 011 builder (sonnet) a/P attempt 1",
            "2026-11-14T01:20:00+00:00 LLM 011 builder -> done [9 turns]: fixed F1 in api.py",
            "2026-11-14T01:21:00+00:00 LLM 012 code-reviewer (sonnet) a/P attempt 2",
            "2026-11-14T01:25:00+00:00 LLM 012 code-reviewer -> RETURN [7 turns]: REJECT: F1 missing test for SWR-12 in api.py:41",
            "2026-11-14T01:26:00+00:00 HUMAN NODE crew:a/P: code review REJECT after 2 rounds"])
        al = w.analyze(txt, now=self._t("2026-11-14T06:00:00+00:00"), lock=None, lim={})
        self.assertEqual({a["kind"] for a in al}, {"REPEAT", "QUESTION-PARKED"})
        self.assertEqual(next(a for a in al if a["kind"] == "QUESTION-PARKED")["severity"], "info")
        self.assertFalse(w.similar("fixed F1 in api.py", "REJECT: F1 missing test for SWR-12"))

    def test_W5_scan_alert_dedup_and_cli(self):
        w = self._w()
        with tempfile.TemporaryDirectory() as d:
            pb = Path(d) / ".phaseb"
            pb.mkdir()
            shutil.copy(self.FX / "events-req001-stall.log", pb / "events.log")
            (pb / "run.lock").write_text("999999999")                 # pid gone
            al = w.scan_ws(d, "REQ-T")
            self.assertEqual([a["kind"] for a in al], ["DEAD"])
            self.assertEqual(len(w.raise_alerts(d, al, desktop=False)), 1)
            self.assertEqual(w.raise_alerts(d, w.scan_ws(d, "REQ-T"), desktop=False), [])   # deduped
            ev = (pb / "events.log").read_text()
            self.assertEqual(ev.count(" WATCHDOG2 DEAD [critical]"), 1)
            self.assertIn("seen", json.loads((pb / "watchdog.json").read_text()))
            p = sh(sys.executable, SCRIPTS / "nivi_watchdog.py", "scan", "--ws", d, "--json")
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertEqual(json.loads(p.stdout)[0]["kind"], "DEAD")
            (pb / "run.lock").unlink()
            p = sh(sys.executable, SCRIPTS / "nivi_watchdog.py", "scan", "--ws", d)
            self.assertEqual((p.returncode, p.stdout.strip()), (0, "watchdog: no alerts"), p.stderr)

    def test_W6_progress_fingerprint(self):
        import progress
        with tempfile.TemporaryDirectory() as d:
            env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                   "GIT_COMMITTER_EMAIL": "t@t"}
            sh("git", "init", "-q", d, env=env)
            (Path(d) / "src").mkdir()
            (Path(d) / "src" / "a.py").write_text("x = 1\n")
            sh("git", "-C", d, "add", "-A", env=env)
            sh("git", "-C", d, "commit", "-qm", "init", env=env)
            f0 = progress.fingerprint(d, ["src"], ["feedback 1"])
            self.assertEqual(f0, progress.fingerprint(d, ["src"], ["feedback 1"]))
            self.assertNotEqual(f0, progress.fingerprint(d, ["src"], ["feedback 2"]))
            (Path(d) / "other.txt").write_text("outside the paths")
            self.assertEqual(f0, progress.fingerprint(d, ["src"], ["feedback 1"]))
            (Path(d) / "src" / "new.py").write_text("y = 2\n")                     # untracked under the paths
            f1 = progress.fingerprint(d, ["src"], ["feedback 1"])
            self.assertNotEqual(f0, f1)
            (Path(d) / "src" / "a.py").write_text("x = 2\n")                       # uncommitted diff
            f2 = progress.fingerprint(d, ["src"], ["feedback 1"])
            self.assertNotEqual(f1, f2)
            store = {}
            t = progress.Tracker(store)
            self.assertEqual(t.seen("builder", f0, pkg="a/P"), "new")
            self.assertEqual(t.seen("builder", f2, pkg="a/P"), "new")
            self.assertEqual(t.seen("builder", f2, pkg="a/P"), "repeated")
            self.assertEqual(t.seen("builder", f0, pkg="a/P"), "repeated")         # cycle back
            self.assertEqual(t.seen("check", f2, pkg="a/P"), "new")                # loops are separate
            self.assertEqual(t.seen("builder", f2, pkg="b/Q"), "new")              # packages are separate
            t.reset("builder", pkg="a/P")
            self.assertEqual(t.seen("builder", f2, pkg="a/P"), "new")
            yaml.safe_load(yaml.safe_dump(store))                                  # persistable with the run state

    def test_W7_capabilities(self):
        import capabilities as cap
        self.assertEqual(cap.who_can_fix("code"), "builder")
        self.assertEqual(cap.who_can_fix("tests"), "test-writer")
        self.assertEqual(cap.who_can_fix("requirement"), "trs-writer")
        self.assertEqual(cap.who_can_fix("environment"), "PO")
        self.assertEqual(cap.who_can_fix("ownership"), "PO")
        self.assertEqual(cap.who_can_fix("something-new"), "PO")
        for art in (cap.HARNESS_KNOWN_RED, cap.TESTS_YAML, cap.TRS, cap.TESTS):          # audit #9
            self.assertFalse(cap.may_write("builder", art), art)
        self.assertEqual(cap.ROLE_WRITES["code-reviewer"], set())
        self.assertEqual(cap.fixers({"code", "tests", "requirement"}), ["trs-writer", "test-writer", "builder"])
        self.assertEqual(cap.fixers({"code", "environment"}), ["PO", "builder"])
        # PR-007: blocked reasons map onto who can fix them
        self.assertEqual(cap.who_can_fix("frozen-tests"), "test-writer")
        self.assertEqual(cap.who_can_fix("requirement-gap"), "trs-writer")
        self.assertEqual(cap.who_can_fix("needs-paths"), "PO")

    def test_W8_blocked_reason_parser_and_role_rule(self):
        sys.path.insert(0, str(SCRIPTS))
        import phaseb as pb
        self.assertEqual(pb.blocked_reason({"status": "blocked", "reason": "frozen-tests"}), "frozen-tests")
        self.assertEqual(pb.blocked_reason({"status": "blocked", "text": 'x\n"reason": "Requirement-Gap"'}),
                         "requirement-gap")
        self.assertIsNone(pb.blocked_reason({"status": "blocked", "reason": "tired"}))
        self.assertIsNone(pb.blocked_reason({"status": "blocked", "summary": "no reason"}))
        self.assertIsNone(pb.blocked_reason(None))
        common = (LIVE / "roles" / "_common.md").read_text()
        self.assertLess(len(common.encode()), 7 * 1024)
        for r_ in pb.BLOCKED_REASONS:
            self.assertIn(f'"{r_}"', common)



# ───────────────────────────── v0.27.1 Phase B flow audit 2026-11-14, section B (engineer B items)

def fake_run(pb, d, st=None):
    """A Run object without a request folder: the real methods (decision, save, log, time_cap) on a temp state."""
    r = object.__new__(pb.Run)
    d = Path(d)
    r.req, r.feature, r.ws, r.root = "REQ-T", "feat", d / "ws", d / "root"
    r.dir = r.ws / ".phaseb"
    r.dir.mkdir(parents=True, exist_ok=True)
    r.root.mkdir(parents=True, exist_ok=True)
    r.sf = r.dir / "state.yaml"
    r.st = {"req": "REQ-T", "feature": "feat", "created": "x", "steps": {}, "packages": {}, "visits": 0,
            "pending": None, "decisions": {}, "loops": {}, "runs": {}, **(st or {})}
    r.request_state = lambda *a, **k: None
    return r


class T_AuditFlow(unittest.TestCase):
    def setUp(self):
        self.pb = load_phaseb()
        self.d = Path(tempfile.mkdtemp(prefix="nivi-audit-"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _ok(self, out=""):
        return subprocess.CompletedProcess([], 0, out, "")

    def test_01_b11_reuses_an_early_fail_only_once(self):
        pb = self.pb
        r = fake_run(pb, self.d, {"early_integration": {"repo-a": {"sha": "s1", "run": "R0", "pass": False, "log": "red"}},
                                  "packages": {"k": {"branch": "nivi/feat-k"}}})
        pb.in_stage = lambda r_: [{"key": "k", "repo": "repo-a"}]
        pb.clone_of = lambda r_, p: self.d
        pb.harness_of = lambda r_, p: self.d / "h.yaml"
        pb.git = lambda c, *a, **k: "s1" if a[0] == "rev-parse" else ""
        pb.sh = lambda *a, **k: self._ok()
        ok, b, log = pb.integrate_repo(r, "repo-a")
        self.assertFalse(ok)
        self.assertEqual(b.name, "R0")
        self.assertNotIn("repo-a", r.st["early_integration"], "a Retry must integrate again, not reuse the FAIL")
        r.st["early_integration"]["repo-a"] = {"sha": "s1", "run": "R1", "pass": True}
        self.assertTrue(pb.integrate_repo(r, "repo-a")[0])
        self.assertIn("repo-a", r.st["early_integration"], "a PASS stays reusable")

    def test_05_B1_baseline_record_kept_on_retry_restart_widen(self):
        pb = self.pb
        rec = {"sha": "base0", "pass": True, "red_ids": ["t.flaky"]}
        r = fake_run(pb, self.d, {"runs": {"baseline": {"repo-a": dict(rec)}}})
        pb.in_stage = lambda r_: [{"key": "k", "repo": "repo-a"}, {"key": "k2", "repo": "repo-b"}]
        pb.clone_of = lambda r_, p: self.d / p["repo"]
        pb.harness_of = lambda r_, p: self.d / "h.yaml"
        calls = []

        def sh(cmd, **k):
            calls.append(cmd)
            return self._ok()
        pb.sh = sh
        # nivi/feat moved on (the feature's own commits): never re-baselined
        pb.git = lambda c, *a, **k: "feat9" if a[0] == "rev-parse" else ""
        pb.junit_fails = lambda out: set()
        pb.write_baseline_red = lambda *a, **k: None
        self.assertEqual(pb.step_baseline(r), pb.DONE)
        self.assertEqual(r.st["runs"]["baseline"]["repo-a"], rec)
        built = [c for c in calls if "harness.py" in str(c[0]) and "--clone" in c]
        self.assertEqual([c[c.index("--clone") + 1] for c in built], [str(self.d / "repo-b")],
                         "only the repo without a record is baselined")
        self.assertIn("repo-b", yaml.safe_load(r.sf.read_text())["runs"]["baseline"], "saved per repo")
        # a red record is re-run on Retry
        r.st["runs"]["baseline"]["repo-a"] = {"sha": "feat9", "pass": False}
        self.assertIsNone(pb.baseline_kept(r, "repo-a", self.d))

    def _runtime_ws(self, r):
        sd = r.ws / "30-system-verification" / "system-tests"
        sd.mkdir(parents=True)
        (sd / "tests.yaml").write_text(yaml.safe_dump([{"test": "SYS-T-01", "scenario": "S1"}]))

    def test_06_ecu_bench_red_and_b14_live_answers_survive_a_restart(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        self._runtime_ws(r)
        res = r.ws / "live" / "results"
        res.mkdir(parents=True)
        (res / "container.xml").write_text('<testsuite><testcase name="ITC-1" file="t/container/a.sh">'
                                           '<failure message="red"/></testcase></testsuite>')
        r.st["runtime"] = {"status": "fail", "ecu_bench": {"file": str(res / "container.xml"), "dir": str(r.ws / "live")}}
        r.st["decisions"]["ecu-bench-red"] = "Accept as known gaps"
        p = {"key": "e/t", "ecu": "e", "team": "t", "repo": "x"}
        (r.ws / "10-teams/e/t").mkdir(parents=True)
        (r.ws / "10-teams/e/t/tests.yaml").write_text(yaml.safe_dump([{"file": "t/container/a.sh"}]))
        pb.in_stage = lambda r_: [p]
        self.assertEqual(pb.step_runtime(r), pb.DONE, "no B14-runtime question again")
        self.assertNotIn("ecu-bench-red", r.st["decisions"])
        self.assertEqual(r.st["runtime"]["status"], "fail", "the recorded live verdict stands")
        # Retry -> back to the owning test writer from the saved results (no new bench run)
        r.st["decisions"]["ecu-bench-red"] = "Retry one more loop"
        r.st["packages"]["e/t"] = {"phase": "done"}
        with self.assertRaises(pb.Rewind):
            pb.step_runtime(r)
        self.assertEqual(r.st["packages"]["e/t"]["phase"], "tests")
        # B14-live Skip while no plan is recorded = not run (was lost: B14-runtime asked again)
        r2 = fake_run(pb, self.d / "two")
        self._runtime_ws(r2)
        r2.st["decisions"]["B14-live"] = "Skip runtime tests (recorded as not run)"
        self.assertEqual(pb.step_runtime(r2), pb.DONE)
        self.assertTrue(r2.st["runtime"]["status"].startswith("not run"))

    def test_07_live_evidence_carries_its_own_release_candidate(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        lv = r.ws / "30-system-verification" / "live"
        for n, rc in (("20261114-1", {"repo-a": "aaa"}), ("20261114-2", {"repo-a": "aaa"}), ("20261114-3", {"repo-a": "bbb"})):
            (lv / n).mkdir(parents=True)
            (lv / n / "rc.json").write_text(json.dumps({"release_candidate": rc}))
        (lv / "20261113-0").mkdir()                        # an old run without a record
        # today's deployed-rc.json is never read for an old run
        (r.ws / "30-system-verification" / "deployed-rc.json").write_text(json.dumps({"ok": True,
                                                                                     "release_candidate": {"repo-a": "bbb"}}))
        self.assertEqual(pb.rc_of_run(r, {"runs": ["20261114-1", "20261114-2"]}), {"release_candidate": {"repo-a": "aaa"}})
        self.assertEqual(pb.rc_of_run(r, {"runs": ["20261114-2", "20261114-3"]}), {}, "mixed RCs are no evidence")
        self.assertEqual(pb.rc_of_run(r, {"runs": ["20261113-0"]}), {})
        (r.ws / "30-system-verification" / "deployed-rc.json").write_text(json.dumps(
            {"ok": True, "at": "2026-11-14T10:00:00+00:00", "release_candidate": {"repo-a": "bbb"}}))
        (lv / "20261113-090000-old").mkdir()
        (lv / "20261115-120000-new").mkdir()
        self.assertEqual(pb.rc_of_run(r, {"runs": ["20261113-090000-old"]}), {}, "armed before the deploy")
        self.assertEqual(pb.rc_of_run(r, {"runs": ["20261115-120000-new"]}), {"release_candidate": {"repo-a": "bbb"}})
        pb.rc_shas = lambda r_: {"repo-a": "bbb111"}
        self.assertIn("older release candidate", pb.rc_stale(r, {"repo-a": "aaa"}))
        self.assertEqual(pb.rc_stale(r, {"repo-a": "bbb"}), "")
        self.assertIn("no release candidate", pb.rc_stale(r, None))
        (lv / "MERGE_FROM").write_text("20261114-1")
        pb.new_deploy(r)
        self.assertFalse((lv / "MERGE_FROM").exists())
        import liverun
        run = self.d / "run"
        run.mkdir()
        ws = self.d / "lws"
        (ws / "30-system-verification").mkdir(parents=True)
        (ws / "30-system-verification" / "deployed-rc.json").write_text(json.dumps({"ok": True,
                                                                                   "release_candidate": {"x": "c1"}}))
        liverun.write_rc(ws, run)
        self.assertEqual(json.loads((run / "rc.json").read_text())["release_candidate"], {"x": "c1"})
        src = SRC[SRC.index("if d2 == LIVE_DONE:"):][:900]
        self.assertIn("rc_stale(r, rc_of_run(r, got)", src)

    def test_08_b13_reuses_only_the_latest_integration_of_the_current_head(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        for rid, case in (("R1", "ITC10_case_ok"), ("R2", "ITC10_case_ok")):
            j = r.ws / "20-ecu-integration/runs" / rid / "results"
            j.mkdir(parents=True)
            (j / "junit.xml").write_text(f'<testsuite><testcase name="{case}"/></testsuite>')
        sd = self.d / "sys"
        sd.mkdir()
        (sd / "a.sh").write_text('replay_case "ITC10_case_ok"')
        rows = [{"test": "A", "script": "a.sh"}]
        pb.rc_shas = lambda r_: {"repo-a": "new"}
        r.st["runs"]["integration"] = [{"run": "R1", "repo": "repo-a", "pass": True, "sha": "new"},
                                       {"run": "R2", "repo": "repo-a", "pass": False, "sha": "new"}]
        self.assertEqual(pb.b11_reuse(r, sd, rows), {}, "an older PASS is not evidence when the latest run failed")
        r.st["runs"]["integration"] = [{"run": "R1", "repo": "repo-a", "pass": True, "sha": "old"}]
        self.assertEqual(pb.b11_reuse(r, sd, rows), {}, "an integration of another commit is not evidence")
        r.st["runs"]["integration"][0]["sha"] = "new"
        self.assertEqual(set(pb.b11_reuse(r, sd, rows)), {"A"})

    def test_10_integration_cause_test_goes_to_the_test_writer(self):
        pb = self.pb
        r = fake_run(pb, self.d, {"packages": {"e/t": {"phase": "done", "attempt": 2}}})
        r.llm = lambda *a, **k: {"status": "done", "cause": "test", "package": "e/t", "text": "the ITC is wrong"}
        b = self.d / "bundle"
        b.mkdir()
        with self.assertRaises(pb.Rewind):
            pb.route_failure(r, "integration", b, "log", 0)
        ps = r.st["packages"]["e/t"]
        self.assertEqual((ps["phase"], ps["cr_reopen"], ps["attempt"]), ("tests", True, 0))
        self.assertEqual(r.st["loops"]["integration"], 1)

    def test_12_sh_timeout_is_rc_124_and_a_stale_current_is_cleared(self):
        p = self.pb.sh([sys.executable, "-c", "import time; print('x', flush=True); time.sleep(5)"], timeout=1)
        self.assertEqual(p.returncode, 124)
        self.assertIn("TIMEOUT", p.stderr)
        with self.assertRaises(RuntimeError):
            self.pb.sh([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1, check=True)
        import liverun
        ws = self.d / "ws"
        run = liverun.live_dir(ws) / "20261114-x"
        run.mkdir(parents=True)
        (run / "pids.json").write_text(json.dumps([{"name": "recorder", "pid": 999999999}]))
        (liverun.live_dir(ws) / "CURRENT").write_text(str(run))
        self.assertTrue(liverun.stale_current(ws))
        self.assertFalse((liverun.live_dir(ws) / "CURRENT").exists())
        (run / "pids.json").write_text(json.dumps([{"name": "me", "pid": os.getpid()}]))
        (liverun.live_dir(ws) / "CURRENT").write_text(str(run))
        self.assertFalse(liverun.stale_current(ws), "a live helper keeps the run armed")
        self.assertIn('_liverun(r, "stop"', SRC[SRC.index('res = _liverun(r, "drive"'):][:400])

    def _crash_run(self, decision_node):
        pb = self.pb
        r = fake_run(pb, self.d, {"pending": {"node": decision_node, "question": "q", "options": ["Go", "Stop here"],
                                              "step": "X"},
                                  "decisions": {decision_node: "Go"}})
        commits = []
        pb.Run = lambda req: r
        pb.commit_spec_state = lambda r_, why: commits.append(why)
        pb.STEPS = ["X"]

        def step(r_):
            assert r_.decision(decision_node) == "Go"
            raise RuntimeError("half-done deploy crashed")
        pb.FN = {"X": step}
        return r, commits

    def test_13_18_a_crash_keeps_the_consumed_answer_and_commits_the_spec_state(self):
        r, commits = self._crash_run("B14-deploy")
        self.assertEqual(self.pb.run("REQ-T"), 1)
        st = yaml.safe_load(r.sf.read_text())
        self.assertEqual(st["decisions"].get("B14-deploy"), "Go", "the answer is not lost")
        self.assertEqual((st["pending"] or {}).get("node"), "B14-deploy")
        self.assertIn("stop at ERROR", commits)
        self.assertIn("SPEC_STATE_TAG}", SRC[SRC.index("def h2(req, by):"):][:1400])
        self.assertIn('commit_spec_state(r, f"after H2', SRC)

    def test_16_lock_checks_decide_widen_status_start(self):
        h = Home()
        fake = fake_phaseb_run()
        try:
            st = h.state()
            st["pending"] = {"node": "B13-setup", "question": "q", "options": ["Retry", "Stop here"], "step": "B13-system"}
            h.state(st)
            (h.ws / ".phaseb/run.lock").write_text(str(fake.pid))
            p = h.pb("decide", "REQ-T", "--choice", "Retry")
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("running", p.stdout + p.stderr)
            self.assertNotIn("B13-setup", h.state()["decisions"])
            p = h.pb("widen", "REQ-T", "--stage", "S1", "--packages", PKG)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("running: yes", h.pb("status", "REQ-T").stdout)
            (h.ws / ".phaseb/run.lock").write_text(str(os.getpid()))      # a live pid, but not a Phase B run
            self.assertIn("running: no", h.pb("status", "REQ-T").stdout)
            self.assertEqual(h.pb("decide", "REQ-T", "--choice", "Retry").returncode, 0)
        finally:
            fake.kill()
            fake.wait()
            h.close()
        body = SRC[SRC.index('if a.cmd == "start":'):][:700]
        self.assertIn("if not lock_alive(", body)
        self.assertNotIn('not r.st.get("factory") and', body, "the pin moves on every start, not only the first")
        fl = (SCRIPTS / "fastlane.py").read_text()
        self.assertIn("nivi_paths.lock_alive(", fl)
        self.assertEqual(SRC.count('Path(f"/proc/{'), 0, "no hand-made run.lock checks left")

    def test_17_widen_and_reopen_reset_run_loops(self):
        pb = self.pb
        r = fake_run(pb, self.d, {"loops": {"integration": 2, "integration-extra": 1, "system": 2, "system-extra": 1,
                                            "ecu-bench": 2, "arch": {"round": 1}},
                                  "disk_released": "x", "system_ready": True})
        pb.reset_run_loops(r)
        self.assertEqual(r.st["loops"], {"arch": {"round": 1}})
        self.assertNotIn("disk_released", r.st)
        self.assertTrue(r.st["system_ready"], "a reopen keeps the system bench")
        pb.reset_run_loops(r, system=True)
        self.assertFalse(r.st["system_ready"])
        h = Home()
        try:
            st = h.state()
            st["loops"], st["disk_released"] = {"integration": 2, "system-extra": 1}, "x"
            h.state(st)
            fb = h.ws / "PR-T.md"
            fb.write_text("problem")
            self.assertEqual(h.pb("reopen", "REQ-T", "--package", PKG, "--feedback", fb).returncode, 0)
            st = h.state()
            self.assertEqual(st["loops"], {})
            self.assertNotIn("disk_released", st)
        finally:
            h.close()
        self.assertIn("reset_run_loops(r, system=True)", SRC[SRC.index('elif a.cmd == "widen":'):][:3000])

    def test_19_answer_refused_when_stopped_and_open_questions_survive_a_restart(self):
        h = Home()
        try:
            st = h.state()
            st["team_questions"] = {f"crew:{PKG}": {"node": f"crew:{PKG}", "pkg": PKG, "question": "q",
                                                    "options": ["Retry", "Stop here"]}}
            st["pending"] = {"node": "B13-setup", "question": "q", "options": ["Retry", "Stop here"], "step": "B13-system"}
            h.state(st)
            p = h.pb("answer", "REQ-T", "--node", f"crew:{PKG}", "--choice", "Retry")
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("decide", p.stdout + p.stderr)
            self.assertFalse((h.ws / ".phaseb/inbox").exists())
        finally:
            h.close()
        pb = self.pb
        node = "crew:e/t"
        r = fake_run(pb, self.d, {"packages": {"e/t": {"phase": "build"}},
                                  "team_questions": {node: {"node": node, "pkg": "e/t", "question": "q",
                                                            "options": ["Retry", "Stop here"]}}})
        pb.in_stage = lambda r_: [{"key": "e/t", "repo": "x"}]
        seen = {"answers": 0, "crew_after": None}

        def answers(r_):
            seen["answers"] += 1
            return {node: "Retry"} if seen["answers"] >= 2 else {}

        def crew(r_, p):
            seen["crew_after"] = seen["answers"]
            r_.st["packages"]["e/t"]["phase"] = "done"
        pb.team_answers, pb.crew, pb.early_integration = answers, crew, (lambda r_, k: [])
        self.assertEqual(pb.step_crews(r), pb.DONE)
        self.assertEqual(seen["crew_after"], 2, "the crew ran only after the answer (no session to re-ask)")

    def test_22_studio_environment_failures_are_not_run(self):
        pb = self.pb
        f = self.d / "row.log"
        f.write_text("Traceback ...\nRuntimeError: preflight blocked: {\"code\": \"MPX\"}\n")
        self.assertEqual(pb.studio_env_reason(f), "")   # audit review #4: the feature's own preflight -> FAIL
        f.write_text("HUMAN_ACTION: sudo rm -rf /tmp/mw_com_lola\n")
        self.assertTrue(pb.studio_env_reason(f))
        f.write_text("verdict simSpeedMin FAIL\n")
        self.assertEqual(pb.studio_env_reason(f), "")
        body = SRC[SRC.index('if a["phase"] == "review":'):][:4000]
        self.assertIn('in ("error", "blocked", "continue")', body)
        self.assertIn("round not consumed", body)

    def test_23_first_session_time_cap_continues_and_the_cap_is_per_role(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        err = {"status": "error", "summary": "no NIVI-RESULT line"}
        self.assertEqual(r.time_cap(dict(err), True, "builder", "e/t", 45)["status"], "continue")
        self.assertEqual(r.time_cap(dict(err), True, "builder", "e/t", 45)["status"], "error", "second cap counts")
        self.assertEqual(r.time_cap({"status": "done"}, False, "builder", "e/t", 45)["status"], "done")
        self.assertEqual(r.time_cap(dict(err), True, "builder", "e/t", 45)["status"], "continue", "reset after a result")
        self.assertEqual(r.time_cap(dict(err), False, "builder", "e/x", 45)["status"], "error", "no cap, no change")
        saved = pb.LIM.get("llm_timeout_min_by_role")
        try:
            pb.LIM["llm_timeout_min_by_role"] = {"builder": 70}
            self.assertEqual(pb.session_cap_min("builder"), 70)
            self.assertEqual(pb.session_cap_min("test-writer"), int(pb.LIM.get("llm_timeout_min", 45)))
        finally:
            if saved is None:
                pb.LIM.pop("llm_timeout_min_by_role", None)
            else:
                pb.LIM["llm_timeout_min_by_role"] = saved

    def test_policy_never_retries_unchanged_input(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        pb.settings_of = lambda req: {"studio_runs": "auto"}
        H = pb.Human
        self.assertIsNone(pb.auto_choice(r, H("B2-blocked", "q", ["Retry after I fixed it", "Stop here"])))
        self.assertIsNone(pb.auto_choice(r, H("system-red", "q", ["Retry", "Stop here"])))
        self.assertIsNone(pb.auto_choice(r, H("B3-x", "q", ["Retry after I fixed it", "Stop here"])))
        self.assertEqual(pb.auto_choice(r, H("integration-red", "q", ["Retry one more loop", "Stop here"])),
                         "Retry one more loop")

    def test_fastlane_since_is_the_newer_of_state_commit_and_rc_tag(self):
        import fastlane
        g = self.d / "specs"
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        sh("git", "init", "-q", g, env=env)

        def commit(msg):
            (g / "f").write_text(msg)
            sh("git", "-C", g, "add", "-A", env=env)
            sh("git", "-C", g, "commit", "-qm", msg, env=env)
            return sh("git", "-C", g, "rev-parse", "HEAD").stdout.strip()
        a = commit("REQ state 1 [phase-b-state]")
        self.assertEqual(fastlane.base_since(g), a)
        b = commit("H2 approved")
        sh("git", "-C", g, "tag", "BL-RC-UC-1-v1.0", env=env)
        self.assertEqual(fastlane.base_since(g), b, "the H2 tag is newer than the last state commit")
        c = commit("REQ state 2 [phase-b-state]")
        self.assertEqual(fastlane.base_since(g), c)


class T_AuditWiring(unittest.TestCase):
    """Audit 2026-11-14 wiring: progress Tracker, blocked-reason routing, capability matrix in crew(); board lock."""
    ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}

    def setUp(self):
        import phaseb as pb
        import capabilities
        import progress
        self.pb, self.cap, self.prog = pb, capabilities, progress
        self.d = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _crew_src(self):
        return ast.get_source_segment(SRC, funcs()["_crew"])

    def _fixture(self):
        c = self.d / "repo"
        sh("git", "init", "-q", "-b", "main", c, env=self.ENV)
        for f in ("src/a.py", "tests/test_a.py", "other/x.txt"):
            (c / f).parent.mkdir(parents=True, exist_ok=True)
            (c / f).write_text("v1\n")
        sh("git", "-C", c, "add", "-A", env=self.ENV)
        sh("git", "-C", c, "commit", "-qm", "base", env=self.ENV)
        ws = self.d / "ws"
        (ws / "10-teams").mkdir(parents=True)
        (ws / "10-teams" / "TRS-a.md").write_text("#### SWR-01\n")

        class R:
            pass
        r = R()
        r.ws = ws
        p = {"key": "e/t", "owned_paths": ["src/"], "trs": "10-teams/TRS-a.md"}
        return r, p, c, {"test_paths": ["tests/"]}

    def test_W1_progress_fp_changes_with_every_input(self):
        pb = self.pb
        r, p, c, hy = self._fixture()
        ps = {"feedback": "red", "last_verdict": "REJECT"}
        fp = pb.progress_fp(r, p, c, hy, ps)
        self.assertEqual(fp, pb.progress_fp(r, p, c, hy, ps))
        (c / "other" / "x.txt").write_text("v2\n")                       # outside owned + test paths: same input
        self.assertEqual(fp, pb.progress_fp(r, p, c, hy, ps))
        changes = []
        (c / "src" / "a.py").write_text("v2\n")
        changes.append(pb.progress_fp(r, p, c, hy, ps))
        (c / "tests" / "test_a.py").write_text("v2\n")
        changes.append(pb.progress_fp(r, p, c, hy, ps))
        (r.ws / "10-teams" / "TRS-a.md").write_text("#### SWR-01\n#### SWR-02\n")
        changes.append(pb.progress_fp(r, p, c, hy, ps))
        changes.append(pb.progress_fp(r, p, c, hy, {**ps, "feedback": "other"}))
        changes.append(pb.progress_fp(r, p, c, hy, {**ps, "last_verdict": "APPROVE"}))
        changes.append(pb.progress_fp(r, p, c, hy, ps, "opus"))
        self.assertEqual(len({fp, *changes}), 7, "every input of a turn changes the fingerprint")

    def test_W2_tracker_repeats_resets_and_survives_yaml(self):
        pb, prog = self.pb, self.prog
        ps = {}
        trk = prog.Tracker(ps.setdefault("progress", {}), pkg="e/t")
        self.assertEqual(trk.count("builder", "a"), 0)
        self.assertEqual(trk.seen("builder", "a"), prog.NEW)
        trk.seen("builder", "b")
        self.assertEqual(trk.count("builder", "a"), 1)                  # A-B-A cycle: a repeat
        self.assertEqual(trk.count("review", "a"), 0)                   # loops are separate
        self.assertEqual(yaml.safe_load(yaml.safe_dump(ps)), ps)        # persisted with the run state
        trk.reset()
        self.assertEqual(trk.count("builder", "a"), 0)
        trk.seen("tests", "x")
        pb.reset_package(ps)                                            # reopen / failure routing: fresh tracker
        self.assertNotIn("progress", ps)

    def test_W3_tracker_wiring_in_crew(self):
        body = self._crew_src()
        self.assertIn('trk = progress.Tracker(ps.setdefault("progress", {}), pkg=k)\n    if d:\n        trk.reset()', body)
        # builder: checked before the harness, recorded only after a check ran (env failure / pause: not a turn)
        i_cnt, i_h = body.index('if fp_b and trk.count("builder", fp_b):'), body.index("t = sh(harness_cmd(r, p, out))\n                    env")
        i_seen = body.index('trk.seen("builder", fp_b)')
        self.assertLess(i_cnt, i_h)
        self.assertLess(i_h, i_seen)
        self.assertLess(body.index("ran_check = True\n                if fp_b:"), i_seen + 1)
        self.assertIn('fp_b = None if recheck or reason == "environment" else progress_fp(r, p, c, hy, ps)', body)
        # A's no-change guards stay in front (one node per event: the tracker is the else-branch)
        self.assertLess(body.index("elif stale:"), i_cnt)
        # review: checked before the session, recorded after a verdict
        self.assertLess(body.index('if trk.count("review", fp_r):'), body.index('res = r.llm("code-reviewer"'))
        self.assertLess(body.index('ps["review_errors"] = 0\n                trk.seen("review", fp_r)'), body.index('ps["reviewed_fp"] = tree_fp(c)'))
        # test writer: checked before the session, recorded after it
        self.assertLess(body.index('if trk.count("tests", fp_t):'), body.index('res = r.llm_c("test-writer"'))
        self.assertLess(body.index('res = r.llm_c("test-writer"'), body.index('trk.seen("tests", fp_t)'))
        # C7 done resets
        self.assertLess(body.index('r.log(f"C7'), len(body))
        self.assertIn("trk.reset()       # audit 2026-11-14: a done package", body)

    def test_W4_every_new_option_has_a_handler(self):
        pb, body = self.pb, self._crew_src()
        # review no-progress node: Accept / Give the builder handled in the review phase
        self.assertIn('if d and ps.get("no_progress") == "review":', body)
        self.assertIn('"Accept the code as is (I take ownership)", "Give the builder 3 more Opus attempts"', body)
        # test-writer nodes: fast lane, give rounds, add paths, retry -- all handled in the tests phase
        tests_part = body[body.index('if ps["phase"] == "tests":\n            # audit'):body.index("fb = f\"\\nRework")]
        handlers = {pb.TW_REQ_GAP_OPTS[0]: 'if d.startswith("Fast lane"):',
                    pb.TW_REQ_GAP_OPTS[1]: 'if d and d.startswith("Give the test writer"):',
                    "Add these paths to the package's owned paths":
                        'if d and d.startswith("Add these paths") and ps.get("needs_paths"):',
                    "Builder fixes the code findings only (no new SWR)": 'if d.startswith("Builder fixes"):',
                    pb.TW_RETRY: "if d and d.startswith(TW_RETRY):"}
        for o, h in handlers.items():
            self.assertIn(h, tests_part, o)
        self.assertEqual(pb.TW_REQ_GAP_OPTS[2], "Stop here")
        self.assertTrue(pb.TW_RETRY.startswith("Retry"))                 # S6 prefix list

    def test_W5_blocked_reason_routing(self):
        pb, cap = self.pb, self.cap
        want = {"requirement-gap": "trs-writer", "frozen-tests": "test-writer", "needs-paths": "PO",
                "environment": "PO", "boundary": "system-integration-architect", "other": "PO"}   # P-006
        self.assertEqual(set(want), set(pb.BLOCKED_REASONS))
        self.assertEqual({x: cap.who_can_fix(x) for x in pb.BLOCKED_REASONS}, want)
        self.assertEqual(pb.blocked_reason({"status": "blocked", "reason": "Environment"}), "environment")
        self.assertEqual(pb.blocked_reason({"text": 'NIVI-RESULT {"status": "blocked", "reason": "needs-paths"}'}),
                         "needs-paths")
        self.assertIsNone(pb.blocked_reason({"reason": "bogus"}))
        body = self._crew_src()
        self.assertIn('reason = blocked_reason(res) if res.get("status") == "blocked" and not recheck else None', body)
        self.assertIn('on_tests = res["status"] == "blocked" and (fixer == "test-writer" if reason else (', body)
        self.assertIn('and (fixer == "trs-writer" if reason else\n                         REQ_GAP_RE.search(', body)
        self.assertIn('if reason == "needs-paths" or (reason is None and (need or re.search(', body)
        self.assertIn('elif reason == "needs-paths" or (on_tests and not ps.get("tests_accepted")):', body)
        # environment: A's one environment node (no second node), no harness run, no attempt counted
        self.assertEqual(body.count('"Retry the check (no builder session)"'), 1)
        self.assertIn('if reason == "environment":\n                    # audit', body)
        self.assertIn('and reason != "environment"', body)                # not swallowed by the idle branch

    def test_W6_test_writer_blocked_reasons(self):
        pb = self.pb
        allowed = ["tests/", "src/"]
        f = pb.tw_blocked_reason
        self.assertIsNone(f({"status": "done"}, allowed))
        self.assertIsNone(f({"status": "blocked", "summary": "the assertion helper is unclear"}, allowed))
        self.assertEqual(f({"status": "blocked", "reason": "environment"}, allowed), "environment")
        self.assertEqual(f({"status": "blocked", "summary": "there is no SWR to trace to"}, allowed), "requirement-gap")
        self.assertEqual(f({"status": "blocked", "needs_paths": ["lib/x.h"]}, allowed), "needs-paths")
        self.assertIsNone(f({"status": "blocked", "needs_paths": ["tests/x.py"]}, allowed))   # it may write those
        body = self._crew_src()
        self.assertIn('if tw_reason in ("requirement-gap", "needs-paths", "environment") and not (', body)
        self.assertLess(body.index("tw_reason = tw_blocked_reason(res, allowed)"),
                        body.index('if res["status"] != "done" or not changed or bad or not (tdir / "tests.yaml")'))
        self.assertIn('ps["tests_round"] -= 1          # not counted against the test writer', body)
        self.assertIn("TW_REQ_GAP_OPTS)", body)

    def test_W7_review_routing_equals_the_old_choice(self):
        """capabilities.fixers(targets) keeps the exact v0.27.1 review routing for every target set."""
        import itertools
        cap = self.cap

        def old(tg, tr_ok):
            if "requirement" in tg:
                return "req-gap"
            if "tests" in tg and "code" in tg and tr_ok:
                return "mixed"
            if "tests" in tg and "code" not in tg:
                return "tests"
            return "builder"

        def new(tg, tr_ok):
            roles = cap.fixers(tg)
            if "trs-writer" in roles:
                return "req-gap"
            if roles == ["test-writer", "builder"] and tr_ok:
                return "mixed"
            if roles == ["test-writer"]:
                return "tests"
            return "builder"
        all_t = ("code", "tests", "requirement")
        for n in range(4):
            for tg in itertools.combinations(all_t, n):
                for tr_ok in (True, False):
                    self.assertEqual(new(set(tg), tr_ok), old(set(tg), tr_ok), (tg, tr_ok))
        body = self._crew_src()
        self.assertIn("roles = capabilities.fixers(tg)", body)
        self.assertLess(body.index("roles = capabilities.fixers(tg)"), body.index('if "trs-writer" in roles:'))

    def test_W8_builder_guard_agrees_with_may_write(self):
        pb, cap = self.pb, self.cap
        r, p, c, hy = self._fixture()
        h, tdir = self.d / "harness.yaml", self.d / "team"
        kinds = {h: cap.HARNESS, r.ws / p["trs"]: cap.TRS, tdir / "tests.yaml": cap.TESTS_YAML,
                 tdir / "known-red.md": cap.HARNESS_KNOWN_RED}
        for role in ("builder", "trs-writer", "test-writer"):
            g = set(pb.guarded_spec_files(r, p, h, tdir, role=role))
            self.assertIn(tdir / "knowledge.md", g)
            for f, kd in kinds.items():
                self.assertEqual(f in g, not cap.may_write(role, kd), (role, f.name))
        self.assertEqual(len(pb.guarded_spec_files(r, p, h, tdir)), 5)           # the builder: none of them
        self.assertNotIn(r.ws / p["trs"], pb.guarded_spec_files(r, p, h, tdir, role="trs-writer"))
        self.assertIn('allow=[trs], role="trs-writer"', ast.get_source_segment(SRC, funcs()["trs_fastlane"]))

    def test_W9_board_uses_the_shared_lock_check(self):
        board = (SCRIPTS / "nivi-board.py").read_text()
        self.assertNotIn('Path(f"/proc/{lock.read_text().strip()}").exists()', board)
        self.assertEqual(board.count("nivi_paths.lock_alive(lock)"), 5)
        import nivi_paths
        lk = self.d / "run.lock"
        lk.write_text(str(os.getpid()))                 # a live pid that is not a Phase B run
        self.assertFalse(nivi_paths.lock_alive(lk))


class T_AuditReview(unittest.TestCase):
    """Independent review of the audit merge (686562a..): behaviour tests on scratch git repos and fake state."""
    ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    STATE = Path.home() / "xverse-tryout" / "hpc" / "specs" / "002-hpc" / ".phaseb" / "state.yaml"

    def setUp(self):
        self.pb = load_phaseb()
        self.d = Path(tempfile.mkdtemp(prefix="nivi-review-"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _git(self, repo, *a):
        p = sh("git", "-C", repo, *a, env=self.ENV)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def _commit(self, c, files, msg):
        for f, txt in files.items():
            (c / f).parent.mkdir(parents=True, exist_ok=True)
            (c / f).write_text(txt)
        self._git(c, "add", "-A")
        self._git(c, "commit", "-qm", msg)

    def _repo(self, c):
        sh("git", "init", "-q", "-b", "main", c, env=self.ENV)
        self._commit(c, {"src/a.py": "a = 1\n", "tests/test_base.py": "def test_base(): pass\n"}, "base")
        return self._git(c, "rev-parse", "HEAD")

    # ── #1 own commits / own tests after a sync merge
    def test_R1_sync_merge_keeps_own_commits_own(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        r.feature = "f"
        c = self.d / "clone"
        bl = self._repo(c)
        self._git(c, "branch", "nivi/f")
        self._git(c, "checkout", "-qb", "nivi/f--e--t", "nivi/f")
        self._commit(c, {"src/a.py": "a = 2\n", "tests/test_t.py": "def test_t(): pass\n"}, "feat(t): impl + tests")
        self._git(c, "checkout", "-q", "nivi/f")
        self._git(c, "merge", "-q", "--no-ff", "-m", "integrate e/t", "nivi/f--e--t")     # B11: first build integrated
        self._commit(c, {"src/b.py": "b = 1\n", "tests/test_o.py": "def test_o(): pass\n"}, "feat(o): other team")
        self._git(c, "checkout", "-q", "nivi/f--e--t")
        pb.sync_branch(r, c, "e/t", "nivi/f--e--t")                  # the real merge of a reopened package
        old = pb.review_base(c, bl, "nivi/f")
        self.assertNotIn("feat(t)", self._git(c, "log", "--format=%s", f"{old}..HEAD"), "reproduces the bug")
        r.st["runs"] = {"baseline": {"repo": {"sha": bl}}}
        p = {"key": "e/t", "repo": "repo", "team": "t", "ecu": "e"}
        ps = {}
        tdir = self.d / "team"
        tdir.mkdir()
        pb.return_to_tests(r, p, c, tdir, ps, "why")
        self.assertTrue(ps.get("cr_reopen"), "the package's own committed implementation -> CR re-entry")
        self.assertEqual(pb.own_test_files(r, p, c, {"test_paths": ["tests/"]}), {"tests/test_t.py"})
        self.assertTrue(pb.is_own("tests.test_t::test_t", {"tests/test_t.py"})
                        or pb.is_own("tests/test_t.py::test_t", {"tests/test_t.py"}))
        # a package built before (head) is implemented even with no commit of its team in range
        c2 = self.d / "clone2"
        bl2 = self._repo(c2)
        r.st["runs"] = {"baseline": {"repo": {"sha": bl2}}}
        ps2 = {}
        pb.return_to_tests(r, p, c2, tdir, ps2, "why")
        self.assertNotIn("cr_reopen", ps2)
        ps2 = {"head": bl2}
        pb.return_to_tests(r, p, c2, tdir, ps2, "why")
        self.assertTrue(ps2["cr_reopen"])

    def test_R1b_req002_studio_package_has_head(self):
        if not self.STATE.exists():
            self.skipTest("REQ-002 state not on this machine")
        st = yaml.safe_load(self.STATE.read_text())
        self.assertTrue(st["packages"]["xverse-studio/XV-STUDIO"].get("head"))

    # ── #2 network vs compile errors, environment loop
    def _out(self, build_log=""):
        out = Path(tempfile.mkdtemp(dir=self.d))
        if build_log:
            (out / "build.log").write_text(build_log)
        return out

    def test_R2_compile_errors_are_not_network(self):
        pb = self.pb
        for txt in ("Compiling aeb/timeout_guard.cpp failed",
                    "aeb/guard.cpp:12:5: error: use of undeclared identifier 'kTimeoutMs'",
                    "error: 'kTimeoutMs' was not declared in this scope",
                    "src/conn.cpp:40: error: no member named 'connection_timed_out'",
                    "ERROR: /ws/aeb/BUILD:3:10: Compiling aeb/timeout.cc failed: (Exit 1)",
                    "FAILED: test_timeout_handling timed out waiting for the result"):
            self.assertEqual(pb.net_failure(txt, self._out()), "", txt)
            self.assertEqual(pb.net_failure("", self._out(txt)), "", txt)
        self.assertEqual(pb.env_failure("aeb/guard.cpp:12: error: kTimeoutMs undeclared", self._out()), "")

    def test_R2b_real_fetch_failures_are_network(self):
        pb = self.pb
        for txt in ("curl: (28) Operation timed out after 30001 milliseconds",
                    "pip._vendor.urllib3.exceptions.ReadTimeoutError: HTTPSConnectionPool(host='pypi.org'): Read timed out.",
                    "ERROR: An error occurred during the fetch of repository 'rules_cc': java.net.SocketTimeoutException: connect timed out",
                    "Error downloading [https://mirror.bazel.build/x.tar.gz] to /cache/x: connection timed out",
                    "fatal: unable to access 'https://github.com/x/y.git/': Could not resolve host: github.com",
                    "fatal: unable to access 'https://github.com/x/y.git/': Failed to connect to github.com port 443: Connection timed out",
                    "git clone https://github.com/x/y timed out after 300 s",
                    "W: Temporary failure in name resolution",
                    "net/http: TLS handshake timeout",
                    "dial tcp 1.2.3.4:443: i/o timeout"):
            self.assertTrue(pb.net_failure(txt, self._out()), txt)
            self.assertTrue(pb.env_failure("", self._out(txt)).startswith("network"), txt)

    # ── a driven builder loop (_crew) with fake sessions and a fake harness
    def _crew_bench(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        r.feature = "f"
        c = r.root / "repo"
        bl = self._repo(c)
        self._git(c, "branch", "nivi/f")
        self._git(c, "checkout", "-qb", "nivi/f--e--t", "nivi/f")
        self._commit(c, {"tests/test_t.py": "def test_t(): assert False\n"}, "test(t): tests + API skeleton for e/t")
        tc = self._git(c, "rev-parse", "HEAD")
        (r.ws / "h.yaml").write_text("test_paths: [tests/]\nsource_paths: [src/]\n")
        p = {"key": "e/t", "repo": "repo", "team": "t", "ecu": "e", "harness": "h.yaml", "owned_paths": ["src/"]}
        r.st["runs"] = {"baseline": {"repo": {"sha": bl}}}
        r.st["packages"]["e/t"] = {"phase": "build", "branch": "nivi/f--e--t", "tests_round": 1, "review_round": 0,
                                   "attempt": 0, "tier": "sonnet", "feedback": None, "tests_commit": tc}
        bench = {"harness": [], "builder": [], "rc": 1, "stdout": "test t: FAIL", "junit": True, "edit": None,
                 "status": "done"}
        real_sh = pb.sh

        def fake_sh(cmd, *a, **k):
            if cmd and cmd[0] == "HARNESS":
                out = Path(cmd[1])
                out.mkdir(parents=True, exist_ok=True)
                bench["harness"].append(out.name)
                if bench["junit"]:
                    fail = "<failure/>" if bench["rc"] else ""
                    (out / "junit.xml").write_text(f'<testsuite><testcase classname="tests.test_t" name="test_t">'
                                                   f'{fail}</testcase></testsuite>')
                return subprocess.CompletedProcess(cmd, bench["rc"], bench["stdout"], "")
            if any("harness.py" in str(x) for x in cmd):
                return subprocess.CompletedProcess(cmd, 0, "", "")
            return real_sh(cmd, *a, **k)

        class Stop(Exception):
            pass

        def llm_c(role, tier, tc_, prompt, cwd, **kw):
            if role != "builder":
                raise Stop(role)
            bench["builder"].append(prompt)
            if bench["edit"]:
                (c / "src" / "a.py").write_text(bench["edit"])
            return {"status": bench["status"], "summary": "done", "text": ""}

        pb.sh = fake_sh
        pb.harness_cmd = lambda r_, p_, out=None, quick=False: ["HARNESS", str(out)]
        pb.package_brief = lambda *a, **k: "brief"
        pb.module_dirs = lambda *a: []
        pb.reference_dirs = lambda *a: []
        pb.settings_of = lambda req: {"references": []}
        pb.guarded_spec_files = lambda *a, **k: []
        pb.foreign_triage = lambda r_, p_, c_, hy, h, ps, out, rc, node, ask=True: (rc, "")
        pb.circle_check = lambda *a, **k: None
        pb.freeze_gate = lambda *a, **k: None
        pb.delta_rc = lambda r_, p_, hy, out, rc: (rc, None)
        pb.testlint_gate = lambda *a, **k: None
        r.llm_c = llm_c

        def llm(role, *a, **k):
            raise Stop(role)
        r.llm = llm
        r.ladder = lambda cls, model, att: model
        r.start_tier = lambda cls: "sonnet"
        self.Stop = Stop
        return r, p, c, bench

    def _turn(self, r, p, decision=None):
        """One _crew run; returns the Human it raised (or 'review' when it reached the review session)."""
        if decision:
            r.st["decisions"][f"crew:{p['key']}"] = decision
        try:
            self.pb._crew(r, p)
        except self.pb.Human as h:
            return h
        except self.Stop as s:
            return str(s)
        return None

    def test_R3_give_builder_after_harness_fix_reaches_the_check(self):
        pb = self.pb
        r, p, c, bench = self._crew_bench()
        h = self._turn(r, p)          # check red, then 2 no-change "done" turns -> the no-change node
        self.assertIsInstance(h, pb.Human)
        self.assertIn("without changing anything", h.question)
        self.assertIn(pb.RECHECK, h.options)
        self.assertEqual(len(bench["harness"]), 1)
        # the conductor fixes the harness and tells the builder to change nothing
        bench["rc"] = 0
        got = self._turn(r, p, "Give the builder 3 more Opus attempts")
        self.assertEqual(len(bench["harness"]), 2, "the check ran on the unchanged tree")
        self.assertEqual(got, "code-reviewer", "green check -> the code review session (not the no-change node)")
        self.assertEqual(r.st["packages"]["e/t"]["phase"], "review")

    def test_R3b_recheck_option_runs_only_the_check(self):
        pb = self.pb
        r, p, c, bench = self._crew_bench()
        self._turn(r, p)
        n_b = len(bench["builder"])
        bench["rc"] = 0
        self._turn(r, p, pb.RECHECK)
        self.assertEqual(len(bench["builder"]), n_b, "no builder session")
        self.assertEqual(len(bench["harness"]), 2)
        self.assertEqual(r.st["packages"]["e/t"]["phase"], "review")

    def test_R2c_environment_node_cannot_loop(self):
        pb = self.pb
        r, p, c, bench = self._crew_bench()
        bench.update(junit=False, edit="a = 9\n",
                     stdout="fatal: unable to access 'https://github.com/x/y.git/': Could not resolve host: github.com")
        h = self._turn(r, p)
        self.assertIn("Retry the check (no builder session)", h.options)
        nb = len(bench["builder"])
        h = self._turn(r, p, "Retry the check (no builder session)")
        self.assertEqual(len(bench["builder"]), nb)
        self.assertEqual(h.options, [pb.ENV_FIXED, "Give the builder 3 more Opus attempts", "Stop here"])
        self.assertIn("same environment result", h.question)
        h = self._turn(r, p, pb.ENV_FIXED)                # same result after the PO's fix: straight back
        self.assertEqual(h.options[0], pb.ENV_FIXED)
        self.assertEqual(len(bench["builder"]), nb)
        self.assertEqual(r.st["packages"]["e/t"]["env_po_retries"], 1)
        self.assertEqual(r.st["packages"]["e/t"]["attempt"], 0, "environment turns are not attempts")

    def test_R7_error_session_is_not_stale(self):
        pb = self.pb
        r, p, c, bench = self._crew_bench()
        ps = r.st["packages"]["e/t"]
        ps["checked_fp"] = pb.tree_fp(c)
        ps["attempt"], ps["tier"] = 0, "opus"
        bench["status"] = "error"
        bench["rc"] = 0
        self._turn(r, p)
        self.assertEqual(len(bench["harness"]), 1, "an error session is checked, not 'no change since'")
        self.assertNotIn("nochange", ps)

    # ── #4 Studio environment markers
    def test_R4_studio_feature_preflight_is_fail(self):
        pb = self.pb
        f = self.d / "row.log"
        cases = {
            "Traceback ...\nRuntimeError: preflight blocked: {\"code\": \"X\"}\n": "",
            "RuntimeError: preflight blocked: [{\"code\": \"MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE\"}]\n": "",
            "HUMAN_ACTION: sudo rm -rf /tmp/mw_com_lola /tmp/score-xverse\n": "bench",
            "Studio is already running and its one-use sign-in token was used: stop it\n": "bench",
            "launcher did not publish bootstrap.json; see x.log\n": "bench",
            "port 8080 is in use\n": "bench",
            "RuntimeError: POST /api/v1/runs: HTTP 409 MPX-ORIGINAL-OWNERSHIP-UNAVAILABLE\n": "bench",
            "FAIL receipts: 0 claim(s) verified\n": "bench",
            "verdict simSpeedMin FAIL\n": "",
        }
        for txt, want in cases.items():
            f.write_text(txt)
            got = pb.studio_env_reason(f)
            self.assertTrue(got.startswith("bench: ") if want else got == "", (txt, got))
        src = (SCRIPTS / "studio_run.py").read_text()
        self.assertIn('raise RuntimeError(f"preflight {pf.get(\'status\')}', src)    # the string the FAIL keys on

    # ── #5 blocked reason only from the result JSON
    def test_R5_blocked_reason_ignores_free_text(self):
        f = self.pb.blocked_reason
        for t in ("Reason: environment variable missing", "for this reason: other teams",
                  "the reason: frozen-tests are wrong", "reason = environment"):
            self.assertIsNone(f({"status": "blocked", "text": t, "summary": t}), t)
        self.assertEqual(f({"status": "blocked", "reason": "environment"}), "environment")
        self.assertEqual(f({"text": 'NIVI-RESULT {"status": "blocked", "reason": "needs-paths"}'}), "needs-paths")

    # ── #6 requirement-gap regex
    def test_R6_requirement_gap_table(self):
        rx = self.pb.REQ_GAP_RE
        pos = ["| R1-02 | major | code | x | Check 1 (trace to an SWR) | No SWR in the index covers it | add |",
               "Check 1 (trace to an SWR) | No SWR in the index covers it",
               "tests are frozen and the TRS has no bridge SWR.", "the TRS has no bridge SWR",
               "there is no SWR to trace to", "PR-007 bridge code has no tests at all and no SWR to trace to",
               "the new bridge code does not trace to an SWR", "untraced code in bridge.cpp"]
        neg = ["all code traces to an SWR", "no requirement findings", "No SWR deviations",
               "no requirements were violated", "no SWRs changed", "no requirement violation, but off-by-one",
               "I need the tests changed; no new SWR needed", "no new SWR is required", "no requirement issues",
               "Fixed the SWR-45 refusal; no SWR-46 change needed", "every function traces to an SWR"]
        for x in pos:
            self.assertTrue(rx.search(x), x)
        for x in neg:
            self.assertFalse(rx.search(x), x)

    # ── #8 watchdog lock
    def test_R8_watchdog_lock_uses_the_shared_check(self):
        import nivi_watchdog as w
        d = self.d / "ph"
        d.mkdir()
        self.assertIsNone(w.lock_state(d))
        (d / "run.lock").write_text(str(os.getpid()))         # alive, but not a Phase B run
        self.assertEqual(w.lock_state(d), "dead")
        pr = fake_phaseb_run()
        try:
            (d / "run.lock").write_text(str(pr.pid))
            self.assertEqual(w.lock_state(d), "alive")
        finally:
            pr.kill()
            pr.wait()

    # ── #9 failed wip restore keeps the ref
    def _conflicting_wip(self, c):
        (c / "src" / "a.py").write_text("a = 'builder'\n")
        ref = self.pb.wip_save(c, "builder e/t 1")
        self.assertTrue(ref)
        self._commit(c, {"src/a.py": "a = 'other'\n"}, "test(t): reworked")
        return ref

    def test_R9_failed_restore_keeps_builder_wip(self):
        pb = self.pb
        r = fake_run(pb, self.d)
        c = self.d / "c9"
        self._repo(c)
        ref = self._conflicting_wip(c)
        (c / "src" / "a.py").write_text("a = 'dirty'\n")        # the apply cannot run over this
        ps = {"builder_wip": ref}
        self.assertFalse(pb.take_builder_wip(r, c, ps, "e/t"))
        self.assertEqual(ps["builder_wip"], ref)
        self.assertTrue(self._git(c, "rev-parse", "--verify", ref))

    def test_R9b_red_path_with_failed_restore(self):
        pb = self.pb
        r, p, c, bench = self._crew_bench()
        ps = r.st["packages"]["e/t"]
        # the builder's parked work conflicts with the reworked tests commit
        (c / "src" / "a.py").write_text("a = 'builder'\n")
        ref = pb.wip_save(c, "builder e/t 1")
        self._commit(c, {"src/a.py": "a = 'tw'\n", "tests/test_t.py": "def test_t(): assert 0\n"},
                     "test(t): tests + API skeleton for e/t")
        ps.update(phase="red", builder_wip=ref, tests_commit=self._git(c, "rev-parse", "HEAD"))
        # the red check commit leaves the reworked a.py in HEAD; the parked builder a.py cannot apply over a dirty one
        real = pb.restore_wip

        def dirty_then_restore(c_, w):
            (c_ / "src" / "a.py").write_text("a = 'dirty'\n")
            return real(c_, w)
        pb.restore_wip = dirty_then_restore
        self._turn(r, p)                 # red as expected -> builder (its later turns do not matter here)
        self.assertEqual(ps["builder_wip"], ref, "a failed restore keeps the ref")
        self.assertTrue(any("could not be restored" in x for x in (r.dir / "events.log").read_text().splitlines()))
        self.assertTrue(bench["builder"], "the builder runs next")
        self.assertNotIn("was restored", bench["builder"][0])
        self.assertIn("could NOT be restored", bench["builder"][0])
