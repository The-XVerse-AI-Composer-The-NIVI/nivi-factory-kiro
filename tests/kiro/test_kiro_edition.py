"""NIVI Factory, Kiro edition: package tests (no LLM, no X-Verse). Run: python3 -m unittest discover -s tests/kiro -v"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

NIVI = Path(__file__).resolve().parents[2]
KIRO_TOOLS = {"read", "write", "shell", "web", "subagent", "@builtin", "@mcp", "*"}


def tracked():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=NIVI, capture_output=True, text=True)
    return [NIVI / p for p in out.stdout.splitlines() if (NIVI / p).is_file()]


class Manifest(unittest.TestCase):
    def test_apm_yml(self):
        m = yaml.safe_load((NIVI / "apm.yml").read_text())
        self.assertEqual(m["name"], "nivi-factory")
        self.assertRegex(str(m["version"]), r"^\d+\.\d+\.\d+$")
        self.assertEqual(m["license"], "Apache-2.0")
        self.assertIn("kiro", m["targets"])
        self.assertIn("start", m["scripts"])

    def test_license_and_readme(self):
        self.assertIn("Apache License", (NIVI / "LICENSE").read_text())
        self.assertIn("Version 2.0", (NIVI / "LICENSE").read_text())
        self.assertTrue((NIVI / "README.md").is_file())


class Primitives(unittest.TestCase):
    def test_generated_primitives_up_to_date(self):
        p = subprocess.run([sys.executable, NIVI / "kiro" / "build_apm.py", "--check"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_agent_tools_are_valid_kiro_values(self):
        for f in (NIVI / ".apm" / "agents").glob("*.agent.md"):
            meta = yaml.safe_load(f.read_text().split("---")[1])
            self.assertTrue(set(meta["tools"]) <= KIRO_TOOLS, f.name)
            self.assertTrue(meta.get("description"), f.name)

    def test_skills_name_matches_folder(self):
        for f in (NIVI / ".apm" / "skills").glob("*/SKILL.md"):
            head = f.read_text().split("---")[1]
            meta = dict(ln.split(":", 1) for ln in head.strip().splitlines() if ":" in ln and not ln.startswith(" "))
            meta = {k.strip(): v.strip() for k, v in meta.items()}
            self.assertEqual(meta["name"], f.parent.name)
            self.assertLessEqual(len(meta["description"]), 1024, f.parent.name)

    def test_conductor_names_only_existing_scripts_and_agents(self):
        text = (NIVI / ".apm" / "skills" / "nivi" / "SKILL.md").read_text()
        for s in set(re.findall(r"scripts/([a-z_\-]+\.(?:py|sh))", text)) | set(re.findall(r"S/([a-z_]+\.py)", text)):
            self.assertTrue((NIVI / "scripts" / s).is_file(), s)
        for a in set(re.findall(r"`(nivi-[a-z-]+)`", text)) - {"nivi-replay", "nivi-kiro"}:
            self.assertTrue((NIVI / ".apm" / "agents" / f"{a}.agent.md").is_file(), a)
        for p in set(re.findall(r"NIVI/claude/commands/([a-z-]+\.md)", text)):
            self.assertTrue((NIVI / "claude" / "commands" / p).is_file(), p)

    def test_kiro_folder_matches_apm(self):
        """.kiro/ is committed so the repo works in Kiro without APM; it must hold every primitive."""
        for f in (NIVI / ".apm" / "agents").glob("*.agent.md"):
            self.assertTrue((NIVI / ".kiro" / "agents" / f.name.replace(".agent.md", ".md")).is_file(), f.name)
        for d in (NIVI / ".apm" / "skills").iterdir():
            self.assertEqual((NIVI / ".kiro" / "skills" / d.name / "SKILL.md").read_text(), (d / "SKILL.md").read_text())
        self.assertIn("inclusion: always", (NIVI / ".kiro" / "steering" / "nivi-kiro.md").read_text())


class NoSensitiveData(unittest.TestCase):
    PATTERNS = {
        "absolute home path": re.compile(r"/home/(?!source/)[a-z][a-z0-9_-]*/"),   # /home/source = inside containers
        "e-mail address": re.compile(r"\b[A-Za-z0-9._%+-]+@(?!localhost\b)(?:[A-Za-z0-9-]+\.)+(?:com|net|org|de|io|eu)\b"),
        "private key": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY"),
        "token": re.compile(r"\b(?:sk-ant-[A-Za-z0-9-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16})\b"),
    }
    ALLOWED_EMAIL = {"noreply@anthropic.com", "nivi-factory@localhost", "git@github.com"}

    def test_no_secrets_paths_or_addresses(self):
        hits = []
        for f in tracked():
            if f.suffix in {".png", ".jpg", ".gz", ".zip", ".pyc"} or "nivi-work" in f.parts:
                continue
            try:
                text = f.read_text()
            except (UnicodeDecodeError, OSError):
                continue
            for what, rx in self.PATTERNS.items():
                for m in rx.finditer(text):
                    if what == "e-mail address" and m.group(0) in self.ALLOWED_EMAIL:
                        continue
                    hits.append(f"{f.relative_to(NIVI)}: {what}: {m.group(0)[:40]}")
        self.assertEqual(hits, [])


class OfflineDemo(unittest.TestCase):
    def test_demo_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "NIVI_TRYOUT_ROOT": tmp}
            p = subprocess.run([sys.executable, NIVI / "scripts" / "nivi_demo.py"], capture_output=True, text=True,
                               env=env, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-2000:])
        self.assertIn("SPECSIM PASS", p.stdout)
        self.assertIn("RESULT: 6/6 checks passed", p.stdout)

    def test_demo_passes_from_a_fresh_clone(self):
        """What a judge gets: only committed files (catches a file that .gitignore keeps out of git)."""
        if subprocess.run(["git", "rev-parse", "HEAD"], cwd=NIVI, capture_output=True).returncode:
            self.skipTest("no commit yet")
        with tempfile.TemporaryDirectory() as tmp:
            clone = Path(tmp) / "nivi"
            subprocess.run(["git", "clone", "-q", str(NIVI), str(clone)], check=True)
            if subprocess.run(["git", "diff", "--quiet", "HEAD"], cwd=NIVI).returncode:
                subprocess.run(f"git -C {NIVI} diff HEAD --binary | git -C {clone} apply",
                               shell=True, check=True)          # uncommitted edits, so the test checks this tree
            for f in subprocess.run(["git", "ls-files", "-o", "--exclude-standard"], cwd=NIVI, capture_output=True,
                                    text=True).stdout.splitlines():
                (clone / f).parent.mkdir(parents=True, exist_ok=True)
                (clone / f).write_bytes((NIVI / f).read_bytes())   # new files not yet committed
            p = subprocess.run([sys.executable, clone / "scripts" / "nivi_demo.py"], capture_output=True, text=True,
                               timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
