import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from arl.browser.process import bounded_process
from arl.contracts import InputError, Policy, State
from arl.domains.patent_casefile import stages as patent_stages
from arl.domains.ui_browser import validate_plan
from arl.input import load_json
from arl.runtime import run

ROOT = Path(__file__).resolve().parents[1]


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "run"

    def patent(self, variant="complete"):
        return load_json(ROOT / "examples/patent/casefile" / f"{variant}.json")

    def ui(self):
        task = load_json(ROOT / "examples/ui/browser/pass.json")
        return State(task, Policy(), base_dir=ROOT / "examples/ui/browser")

    def test_browser_plan_validates_without_model(self):
        state = self.ui()
        validate_plan(state)
        self.assertEqual(state.artifacts["ui-plan"]["planned_actions"], 6)

    def test_reliable_rejects_css(self):
        state = self.ui()
        state.task["ui_cases"][0]["steps"][0]["locator"] = {"by": "css", "value": "input"}
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_fast_accepts_css(self):
        state = self.ui()
        state.task["execution_policy"] = "fast"
        state.task["ui_cases"][0]["steps"][0]["locator"] = {"by": "css", "value": "input"}
        validate_plan(state)

    def test_browser_cannot_escape_fixture_directory(self):
        state = self.ui()
        state.task["fixture"] = "../../../private.html"
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_browser_case_requires_assertion(self):
        state = self.ui()
        state.task["ui_cases"][0]["steps"].pop()
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_browser_arbitrary_script_action_rejected(self):
        state = self.ui()
        state.task["ui_cases"][0]["steps"][0]["action"] = "evaluate"
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_browser_unknown_source_rejected(self):
        state = self.ui()
        state.task["ui_cases"][0]["source_refs"] = ["missing"]
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_browser_output_path_from_case_id_rejected(self):
        state = self.ui()
        state.task["ui_cases"][0]["id"] = "../escape"
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_browser_action_budget(self):
        state = self.ui()
        state.task["ui_cases"][0]["steps"] *= 50
        with self.assertRaises(InputError):
            validate_plan(state)

    def test_missing_browser_dependency_blocks(self):
        state = self.ui()
        with patch("arl.domains.ui_browser.shutil.which", return_value=None):
            result = run(state.task, self.output, base_dir=state.base_dir)
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertTrue((self.output / "result.json").exists())

    def test_hard_process_timeout_terminates_worker(self):
        with self.assertRaisesRegex(InputError, "hard time budget"):
            bounded_process([sys.executable, "-c", "import time; time.sleep(10)"], timeout=0.15)

    def test_disclosure_draft_keeps_unverified_effect(self):
        result = run(self.patent(), self.output)
        self.assertEqual(result["gate"], "DEGRADED")
        self.assertFalse(result["release_ready"])
        document = (self.output / "disclosure.md").read_text()
        self.assertIn("假设，待验证", document)
        self.assertIn("人工核对耗时可能减少", document)
        self.assertTrue(load_json(self.output / "disclosure-validation.json")["passed"])

    def test_unknown_effect_stays_explicit(self):
        run(self.patent("gap"), self.output)
        document = load_json(self.output / "disclosure.json")
        effect = next(s for s in document["sections"] if s["kind"] == "effect")["facts"][0]
        self.assertIsNone(effect["text"])
        self.assertEqual(effect["status"], "unknown")

    def test_search_plan_does_not_fabricate_results(self):
        run(self.patent(), self.output)
        plan = load_json(self.output / "search-plan.json")
        self.assertEqual(plan["status"], "NOT_EXECUTED")
        self.assertIsNone(plan["result_count"])
        self.assertEqual(plan["results"], [])

    def test_strict_disclosure_blocks_unresolved_materials(self):
        self.assertEqual(run(self.patent(), self.output, Policy("strict"))["gate"], "BLOCKED")

    def test_fabricated_patent_quote_rejected(self):
        task = self.patent()
        task["casefile"]["facts"][0]["evidence"][0]["quote"] = "效率提高了90%"
        self.assertEqual(run(task, self.output)["gate"], "BLOCKED")
        self.assertFalse((self.output / "disclosure.md").exists())

    def test_reported_fact_without_evidence_exposed(self):
        task = self.patent()
        task["casefile"]["facts"][0]["evidence"] = []
        result = run(task, self.output)
        self.assertIn("MATERIAL_EVIDENCE_GAP", [f["code"] for f in result["findings"]])

    def test_missing_mechanism_exposed(self):
        task = self.patent()
        task["casefile"]["facts"] = [f for f in task["casefile"]["facts"] if f["kind"] != "mechanism"]
        result = run(task, self.output)
        self.assertIn("REQUIRED_MATERIAL_GAP", [f["code"] for f in result["findings"]])

    def test_mechanism_requires_inputs_outputs(self):
        task = self.patent()
        del task["casefile"]["facts"][2]["inputs"]
        self.assertEqual(run(task, self.output)["gate"], "BLOCKED")

    def test_invalid_material_status_rejected(self):
        task = self.patent()
        task["casefile"]["facts"][0]["status"] = "verified"
        self.assertEqual(run(task, self.output)["gate"], "BLOCKED")

    def test_disclosure_change_is_independently_detected(self):
        pipeline = patent_stages()
        def corrupt(state):
            state.artifacts["disclosure"]["sections"][0]["facts"][0]["text"] = "不同事实"
        pipeline.insert(5, ("Corrupt disclosure", corrupt))
        self.assertEqual(run(self.patent(), self.output, stages=pipeline)["gate"], "BLOCKED")
        self.assertFalse(load_json(self.output / "disclosure-validation.json")["passed"])

    def test_manifest_includes_generated_disclosure(self):
        run(self.patent(), self.output)
        self.assertIn("disclosure.md", load_json(self.output / "manifest.json")["files"])


if __name__ == "__main__":
    unittest.main()
