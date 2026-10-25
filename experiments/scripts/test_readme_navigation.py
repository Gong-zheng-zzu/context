from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ReadmeNavigationTest(unittest.TestCase):
    def test_readme_is_the_repository_entrypoint(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for required in (
            "docker compose up -d --build",
            "competition_console.html?mode=fixture",
            "experiments/scripts/smoke_test.py",
            "不得生成伪造结果",
            "effective.env",
            "AI Agent 记忆安全控制台",
            "experiments/training/prepare_causal_dataset.py",
        ):
            self.assertIn(required, readme)

    def test_role_selection_exposes_only_verified_competition_entries(self):
        page = (ROOT / "web" / "role_selection.html").read_text(encoding="utf-8")
        for entry in (
            "competition_console.html?mode=fixture#securityStatus",
            "三维协同记忆图.html?mode=fixture",
            "competition_console.html?mode=fixture#rrfAuditStatus",
            "deletion_proof.html?mode=fixture",
        ):
            self.assertIn(entry, page)
        self.assertNotIn('受控扩展能力', page)


if __name__ == "__main__":
    unittest.main()
