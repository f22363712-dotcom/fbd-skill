import tempfile
import unittest
from pathlib import Path

from scripts.install_rules import install_rules
from scripts.install_skills import build_install_plan, install_plan
from scripts.validate_catalog import validate_catalog


class CatalogTests(unittest.TestCase):
    def test_catalog_is_consistent(self):
        self.assertEqual(validate_catalog(), [])

    def test_install_plan_contains_twenty_distinct_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            plan = build_install_plan(Path(directory))
        names = [name for name, _, _ in plan]
        self.assertEqual(len(names), 20)
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("project-compass", names)
        self.assertIn("repo-steward", names)
        self.assertIn("project-challenge-lab", names)
        self.assertIn("gate", names)
        self.assertIn("hackathon-practice", names)
        self.assertIn("recall-loop", names)
        self.assertIn("memory-dreaming", names)
        self.assertIn("deep-research", names)
        self.assertIn("ui-taste-elevation", names)
        self.assertIn("code-video-generator", names)
        self.assertIn("computer-use-lite", names)
        self.assertIn("gemini", names)
        self.assertIn("gemini-research", names)
        for _, source, _ in plan:
            self.assertTrue((source / "SKILL.md").is_file())

    def test_installer_copies_twenty_discoverable_skills(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "skills"
            plan = build_install_plan(target)
            install_plan(plan)
            installed = sorted(path.parent.name for path in target.glob("*/SKILL.md"))

        self.assertEqual(
            installed,
            sorted(
                [
                    "project-compass",
                    "sop-creator",
                    "actor-reader",
                    "socratic-discuss",
                    "skill-review",
                    "postmortem-note",
                    "repo-steward",
                    "human-elite-english",
                    "article",
                    "project-challenge-lab",
                    "gate",
                    "hackathon-practice",
                    "recall-loop",
                    "memory-dreaming",
                    "deep-research",
                    "ui-taste-elevation",
                    "code-video-generator",
                    "computer-use-lite",
                    "gemini",
                    "gemini-research",
                ]
            ),
        )


class RulesInstallerTests(unittest.TestCase):
    def test_fenced_install_update_and_uninstall_preserve_private_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "GEMINI.md"
            private_header = "## My Private Rules\n- Keep my local shortcut.\n"
            target.write_text(private_header, encoding="utf-8")

            res1 = install_rules(client="gemini", target=target, lang="zh")
            self.assertTrue(res1["ok"])
            text1 = target.read_text(encoding="utf-8")
            self.assertTrue(text1.startswith(private_header))
            self.assertEqual(text1.count("<!-- fbd-rules:begin"), 1)
            self.assertEqual(text1.count("<!-- fbd-rules:end -->"), 1)

            res2 = install_rules(client="gemini", target=target, lang="en")
            self.assertTrue(res2["ok"])
            text2 = target.read_text(encoding="utf-8")
            self.assertTrue(text2.startswith(private_header))
            self.assertEqual(text2.count("<!-- fbd-rules:begin lang=en -->"), 1)
            self.assertEqual(text2.count("<!-- fbd-rules:end -->"), 1)
            self.assertIn("Inspect Reality & Research", text2)

            res3 = install_rules(client="gemini", target=target, uninstall=True)
            self.assertTrue(res3["ok"])
            self.assertTrue(res3["changed"])
            self.assertEqual(target.read_text(encoding="utf-8"), private_header)

    def test_claude_rules_standalone_install_and_uninstall(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "rules" / "fbd-agent-constitution.md"
            res1 = install_rules(client="claude-rules", target=target, lang="en")
            self.assertTrue(res1["ok"])
            self.assertTrue(target.is_file())
            self.assertIn("<!-- fbd-rules:begin lang=en -->", target.read_text(encoding="utf-8"))

            res2 = install_rules(client="claude-rules", target=target, uninstall=True)
            self.assertTrue(res2["ok"])
            self.assertTrue(res2["changed"])
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
