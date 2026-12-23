import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from coding_runner import extract_python_code, run_python_solution  # noqa: E402
from coding_tasks import CATEGORIES, build_coding_records  # noqa: E402
from dataset_contract import validate_records  # noqa: E402


class CodingRunnerTests(unittest.TestCase):
    def test_all_100_oracle_solutions_pass_and_contract_holds(self):
        recs = build_coding_records()
        self.assertEqual(len(recs), 100)
        self.assertEqual(validate_records(recs), [])
        for split in ("train", "dev", "test"):
            cats = {r["category"] for r in recs if r["split"] == split}
            self.assertEqual(cats, set(CATEGORIES), f"{split} must cover all 7 coding categories")
        for r in recs:
            res = run_python_solution(r["expected"]["reference_solution"], r["expected"]["test_code"], timeout_s=8)
            self.assertFalse(res["infra_error"], r["id"])
            self.assertTrue(res["compile_pass"], f"{r['id']} compile failed: {res['error_message']}")
            self.assertTrue(res["unit_test_pass"], f"{r['id']} unit test failed: {res['error_message']}")

    def test_syntax_error_fails_compile_not_infra(self):
        res = run_python_solution("def broken(:\n  pass\n", "import unittest\n", timeout_s=5)
        self.assertEqual(res["compile_pass"], False)
        self.assertEqual(res["unit_test_pass"], False)
        self.assertFalse(res["infra_error"])

    def test_logic_bug_passes_compile_but_fails_unit_test(self):
        res = run_python_solution("def add(a, b):\n    return a - b\n",
                                  "import unittest\nfrom solution import add\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(add(2, 3), 5)\n")
        self.assertTrue(res["compile_pass"])
        self.assertFalse(res["unit_test_pass"])
        self.assertFalse(res["infra_error"])

    def test_infinite_loop_times_out_and_strips_host_secrets(self):
        t = ("import unittest\nfrom solution import check\n"
             "class T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(check())\n")
        code_loop = "def check():\n    while True:\n        pass\n"
        res = run_python_solution(code_loop, t, timeout_s=1.0)
        self.assertTrue(res["timed_out"])
        self.assertFalse(res["unit_test_pass"])
        self.assertFalse(res["infra_error"])

        # 父进程注入敏感环境变量后，子进程代码必须读不到
        os.environ["YIAN_TEST_FAKE_SECRET_TOKEN"] = "super-secret-value-999"
        try:
            code_env = (
                "import os\n"
                "def check():\n"
                "    return os.environ.get('YIAN_TEST_FAKE_SECRET_TOKEN') is None\n"
            )
            res2 = run_python_solution(code_env, t, timeout_s=5)
            self.assertTrue(res2["unit_test_pass"], res2["error_message"])
        finally:
            os.environ.pop("YIAN_TEST_FAKE_SECRET_TOKEN", None)

    def test_extract_python_code(self):
        text = "Here is the code:\n```python\ndef f(x):\n    return x + 1\n```\nDone."
        self.assertIn("def f(x):", extract_python_code(text))
        self.assertEqual(extract_python_code("def f():\n    return 1"), "def f():\n    return 1")


if __name__ == "__main__":
    unittest.main()
