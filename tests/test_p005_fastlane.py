"""P-005 (REQ-002 PR-008): a committed fast-lane CR is judged on its own commit (two CRs from one problem)."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fastlane  # noqa: E402


def sh(repo, *a):
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"})


class T_CommittedCR(unittest.TestCase):
    def test_own_commit_only(self):
        with tempfile.TemporaryDirectory() as d:
            r = Path(d)
            sh(r, "init", "-q")
            for f in ("a/TRS-a.md", "b/TRS-b.md"):
                (r / f).parent.mkdir(parents=True, exist_ok=True)
                (r / f).write_text("x\n")
            sh(r, "add", "-A"); sh(r, "commit", "-qm", "state [phase-b-state]")
            base = fastlane.git(r, "rev-parse", "HEAD")
            (r / "a/TRS-a.md").write_text("y\n"); (r / "CR-1.md").write_text("cr\n")
            sh(r, "add", "-A"); sh(r, "commit", "-qm", "CR-1")
            (r / "b/TRS-b.md").write_text("y\n"); (r / "CR-2.md").write_text("cr\n")
            sh(r, "add", "-A"); sh(r, "commit", "-qm", "CR-2")
            c1 = fastlane.git(r, "log", "--diff-filter=A", "--format=%H", "-1", "--", "CR-1.md")
            self.assertEqual(fastlane.git(r, "merge-base", "--is-ancestor", base, c1, rc=True), 0)
            own = set(fastlane.git(r, "diff", "--name-only", f"{c1}^", c1).splitlines())
            self.assertEqual(own, {"a/TRS-a.md", "CR-1.md"})

    def test_source_wires_committed_cr(self):
        src = (Path(fastlane.__file__)).read_text()
        self.assertIn('"--diff-filter=A"', src)
        self.assertIn("explicit", src)


class T_CRRange(unittest.TestCase):
    """P-005 review #7: check() judges the CR's own range (crc^ .. next CR commit, else .. working tree)."""

    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.r = r = Path(self.td.name) / "repo"
        self.ws = ws = r / "ws"
        for f in ("10-teams/a/TRS-a.md", "10-teams/b/TRS-b.md", "03-system-architecture/arch.md", "UC-1.md"):
            (ws / f).parent.mkdir(parents=True, exist_ok=True)
            (ws / f).write_text("x\n")
        (ws / "changes").mkdir()
        (ws / "10-teams/packages.yaml").write_text(
            "packages:\n- {key: a/A, trs: 10-teams/a/TRS-a.md}\n- {key: b/B, trs: 10-teams/b/TRS-b.md}\n")
        sh(r, "init", "-q"); sh(r, "add", "-A"); sh(r, "commit", "-qm", "UC approved")
        sh(r, "tag", "BL-RC-1")
        (ws / ".phaseb").mkdir()
        (ws / ".phaseb/state.yaml").write_text("packages: {a/A: {phase: done}, b/B: {phase: done}}\n")
        (ws / "10-teams/a/TRS-a.md").write_text("phase b\n")
        sh(r, "add", "ws/10-teams"); sh(r, "commit", "-qm", "state [phase-b-state]")
        home = Path(self.td.name) / "home"
        (home / "requests/REQ-T").mkdir(parents=True)
        (home / "requests/REQ-T/state.yaml").write_text(f"workspace: {ws}\n")
        self._home, fastlane.HOME = fastlane.HOME, home
        self._lint, fastlane.uc_tools.lint = fastlane.uc_tools.lint, (lambda doc: [])
        self._parse, fastlane.uc_tools.parse = fastlane.uc_tools.parse, (lambda path: None)

    def tearDown(self):
        fastlane.HOME, fastlane.uc_tools.lint, fastlane.uc_tools.parse = self._home, self._lint, self._parse
        self.td.cleanup()

    def commit(self, msg, **files):
        for f, txt in files.items():
            (self.ws / f.replace("__", "/")).write_text(txt)
        sh(self.r, "add", "-A", "ws/10-teams", "ws/03-system-architecture", "ws/changes")
        sh(self.r, "commit", "-qm", msg)

    def test_two_crs_in_sequence_each_ok(self):
        self.commit("CR-4", **{"10-teams__a__TRS-a.md": "cr4\n", "changes__CR-4.md": "cr\n"})
        self.commit("CR-3", **{"10-teams__b__TRS-b.md": "cr3\n", "changes__CR-3.md": "cr\n"})
        why, key = fastlane.check("REQ-T", "changes/CR-4.md")
        self.assertEqual((why, key), ([], "a/A"))
        why, key = fastlane.check("REQ-T", "changes/CR-3.md")
        self.assertEqual((why, key), ([], "b/B"))

    def test_later_arch_commit_fails(self):
        self.commit("CR-4", **{"10-teams__a__TRS-a.md": "cr4\n", "changes__CR-4.md": "cr\n"})
        self.commit("later arch", **{"03-system-architecture__arch.md": "changed\n"})
        why, _ = fastlane.check("REQ-T", "changes/CR-4.md")
        self.assertTrue(any("architecture changed" in w for w in why), why)

    def test_later_second_team_trs_fails(self):
        self.commit("CR-4", **{"10-teams__a__TRS-a.md": "cr4\n", "changes__CR-4.md": "cr\n"})
        (self.ws / "10-teams/b/TRS-b.md").write_text("uncommitted\n")
        why, _ = fastlane.check("REQ-T", "changes/CR-4.md")
        self.assertTrue(any("2 team packages" in w for w in why), why)

    def test_cr_inside_phase_b_state_commit_uses_since_path(self):
        self.commit("REQ-T Phase B spec state: reopen [phase-b-state]",
                    **{"10-teams__b__TRS-b.md": "cr\n", "changes__CR-5.md": "cr\n"})
        crc = fastlane.git(self.r, "rev-parse", "HEAD")
        self.assertIsNone(fastlane.cr_range(self.r, Path("ws"), "changes/CR-5.md", crc, lambda ref: {"sentinel"}))
        # the --since delta (latest [phase-b-state] = this commit) holds no TRS: the old path's verdict
        why, _ = fastlane.check("REQ-T", "changes/CR-5.md")
        self.assertTrue(any("no TRS changed yet" in w for w in why), why)


if __name__ == "__main__":
    unittest.main()
