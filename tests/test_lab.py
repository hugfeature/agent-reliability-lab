import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from arl.contracts import Policy
from arl.domains.testcases import stages as testcase_stages
from arl.runtime import run

ROOT = Path(__file__).resolve().parents[1]


def fixture(name="normal", domain="testcases"):
    return json.loads((ROOT / "examples" / domain / f"{name}.json").read_text())


class LabTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "run"

    def execute(self, task=None, **kwargs):
        return run(fixture() if task is None else task, self.out, **kwargs)

    def artifact(self, name):
        return json.loads((self.out / name).read_text())

    def test_normal_never_auto_releases(self):
        result = self.execute()
        self.assertEqual(result["gate"], "NEEDS_REVIEW")
        self.assertFalse(result["release_ready"])
        self.assertEqual(result["metrics"]["llm_calls"], 0)
        self.assertEqual(len(self.artifact("cases.json")), 4)

    def test_cross_section_preserves_both_sources(self):
        self.execute(fixture("cross-section"))
        for case in self.artifact("cases.json"):
            self.assertEqual(set(case["source_refs"]), {"demo-spec#state", "demo-spec#permission"})

    def test_direct_gap_stays_unknown(self):
        result = self.execute(fixture("gap"))
        self.assertEqual(result["gate"], "DEGRADED")
        self.assertEqual(result["draft_status"], "NEEDS_CLARIFICATION")
        case = self.artifact("cases.json")[0]
        self.assertIsNone(case["expected"])
        self.assertEqual(case["status"], "NEEDS_CLARIFICATION")

    def test_strict_gap_blocks_same_pipeline(self):
        result = self.execute(fixture("gap"), policy=Policy("strict"))
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertTrue((self.out / "cases.json").exists())
        self.assertEqual(result["metrics"]["steps"], 7)

    def test_strict_clean_still_needs_human(self):
        self.assertEqual(self.execute(policy=Policy("strict"))["gate"], "NEEDS_REVIEW")

    def test_dangling_reference_blocks(self):
        task = fixture()
        task["requirements"][0]["source_refs"] = ["nonexistent"]
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")
        self.assertFalse((self.out / "cases.json").exists())

    def test_missing_evidence_is_visible(self):
        task = fixture()
        task["requirements"][0]["source_refs"] = []
        result = self.execute(task)
        self.assertEqual(result["gate"], "DEGRADED")
        self.assertIn("MISSING_EVIDENCE", [f["code"] for f in result["findings"]])

    def test_unknown_scope_blocks(self):
        task = fixture()
        task["scope"] = ["unknown"]
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")

    def test_duplicate_requirement_blocks(self):
        task = fixture()
        task["requirements"] *= 2
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")

    def test_no_scenarios_does_not_claim_coverage(self):
        task = fixture()
        task["requirements"][0]["scenarios"] = []
        self.assertEqual(self.execute(task)["gate"], "DEGRADED")

    def test_malformed_data_blocks(self):
        task = fixture()
        task["requirements"][0]["scenarios"][0]["data"] = "quantity=3"
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")

    def test_non_synthetic_data_rejected(self):
        task = fixture()
        task["data_origin"] = "production"
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")

    def test_invalid_envelope(self):
        self.assertEqual(self.execute([])["gate"], "BLOCKED")

    def test_step_budget_keeps_partial_evidence(self):
        result = self.execute(policy=Policy(max_steps=2))
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertEqual(result["metrics"]["steps"], 2)
        self.assertTrue((self.out / "context-pack.json").exists())
        self.assertFalse((self.out / "cases.json").exists())

    def test_elapsed_budget(self):
        now = [0.0]
        def slow(state):
            now[0] = 2.0
        result = self.execute(policy=Policy(max_seconds=1), clock=lambda: now[0],
                              stages=[("Slow", slow)])
        self.assertEqual(result["gate"], "BLOCKED")

    def test_transient_retry_is_bounded(self):
        def timeout(state):
            raise TimeoutError()
        result = self.execute(stages=[("Transient", timeout)])
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertEqual(result["metrics"]["steps"], 2)
        self.assertEqual(result["metrics"]["retries"], 1)

    def test_transient_retry_can_recover(self):
        count = [0]
        def transient(state):
            count[0] += 1
            if count[0] == 1:
                raise TimeoutError()
        result = self.execute(stages=[("Transient", transient)])
        self.assertEqual(result["gate"], "NEEDS_REVIEW")
        self.assertEqual(result["metrics"]["retries"], 1)

    def test_failed_retry_discards_partial_mutation(self):
        def timeout(state):
            state.artifacts["uncommitted"] = {"partial": True}
            raise TimeoutError()
        self.execute(stages=[("Transient", timeout)])
        self.assertFalse((self.out / "uncommitted.json").exists())

    def test_arbitrary_errors_do_not_loop_or_leak(self):
        def broken(state):
            raise RuntimeError("sensitive-marker")
        result = self.execute(stages=[("Broken", broken)])
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertEqual(result["metrics"]["retries"], 0)
        self.assertNotIn("sensitive-marker", (self.out / "result.json").read_text())

    def test_independent_validator_detects_corruption(self):
        pipeline = testcase_stages()
        def corrupt(state):
            state.artifacts["cases"][0]["expected"] = "编造结果"
        pipeline.insert(5, ("Corrupt", corrupt))
        result = self.execute(stages=pipeline)
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertFalse(self.artifact("validation.json")["passed"])

    def test_missing_case_detected(self):
        pipeline = testcase_stages()
        def drop(state):
            state.artifacts["cases"].pop()
        pipeline.insert(5, ("Drop", drop))
        self.assertEqual(self.execute(stages=pipeline)["gate"], "BLOCKED")

    def test_nested_case_mutation_does_not_mutate_validator_oracle(self):
        pipeline = testcase_stages()
        def corrupt(state):
            state.artifacts["cases"][0]["data"]["quantity"] = 999
            state.artifacts["cases"][0]["steps"].append("额外步骤")
        pipeline.insert(5, ("Corrupt nested fields", corrupt))
        self.assertEqual(self.execute(stages=pipeline)["gate"], "BLOCKED")
        original = self.artifact("requirements.json")[0]["scenarios"][0]
        self.assertEqual(original["data"]["quantity"], 3)
        self.assertNotIn("额外步骤", original["steps"])

    def test_csv_no_blank_rows_and_field_values_preserved(self):
        self.execute()
        with (self.out / "cases.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 4)
        self.assertEqual(json.loads(rows[0]["data"]), {"quantity": 3})
        self.assertEqual(json.loads(rows[0]["steps"])[0], "设置 quantity = 3")

    def test_ui_failure_blocks(self):
        self.assertEqual(self.execute(fixture("failure", "ui"))["gate"], "BLOCKED")
        self.assertFalse(self.artifact("assertions.json")[0]["passed"])

    def test_ui_pass_still_review(self):
        self.assertEqual(self.execute(fixture("pass", "ui"))["gate"], "NEEDS_REVIEW")

    def test_ui_missing_observation_not_equal_to_null(self):
        task = fixture("pass", "ui")
        task["observations"] = {}
        task["checks"][0]["expected"] = None
        self.assertEqual(self.execute(task)["gate"], "BLOCKED")

    def test_patent_only_organizes_materials(self):
        self.assertEqual(self.execute(fixture("materials", "patent"))["gate"], "DEGRADED")
        self.assertEqual(self.artifact("candidate-brief.json")["patentability"], "NOT_ASSESSED")

    def test_manifest_matches_files(self):
        import hashlib
        self.execute()
        for name, digest in self.artifact("manifest.json")["files"].items():
            self.assertEqual(hashlib.sha256((self.out / name).read_bytes()).hexdigest(), digest)

    def test_existing_run_not_overwritten(self):
        self.execute()
        original = (self.out / "result.json").read_bytes()
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual((self.out / "result.json").read_bytes(), original)

    def test_cli_exit_codes(self):
        for index, (policy, expected) in enumerate((("direct", 0), ("strict", 2))):
            result = subprocess.run([sys.executable, "-m", "arl", "run",
                "examples/testcases/gap.json", "--out", str(Path(self.tmp.name) / str(index)),
                "--policy", policy], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, expected, result.stderr)

    def test_invalid_budgets(self):
        for kwargs in ({"max_steps": 0}, {"max_seconds": float("nan")},
                       {"max_seconds": float("inf")}, {"max_retries": -1}):
            with self.assertRaises(ValueError):
                Policy(**kwargs)


if __name__ == "__main__":
    unittest.main()
