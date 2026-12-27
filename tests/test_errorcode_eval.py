"""Mutate the checker's submissions, never the reference labels."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from arl.contracts import InputError
from arl.errorcode_eval import score
from arl.input import load_json
from scripts.evaluate_errorcodes import SOURCE, evaluate


class IndependentScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.out = Path(temp.name) / "baseline"
        cls.gold = load_json(SOURCE / "gold.json")
        cls.result = evaluate(cls.out)
        cls.original = load_json(cls.out / "predictions.json")

    def setUp(self):
        self.submission = deepcopy(self.original)
        self.cases = {row["case_id"]: row for row in self.submission["cases"]}

    def assess(self):
        report = score(self.gold, self.submission)
        self.assertFalse(report["passed"])
        return report

    def test_fixed_control_matrix_and_throw_sites(self):
        self.assertTrue(self.result["passed"], self.result)
        self.assertFalse(self.result["release_ready"])
        self.assertEqual(self.result["overall"]["cases"], 21)
        self.assertEqual(self.result["splits"]["transfer"]["cases"], 5)
        self.assertEqual(self.result["overall"]["fault_recall"]["denominator"], 5)
        self.assertEqual(self.result["overall"]["overclaims"], [])
        self.assertNotEqual(self.cases["B03"]["throw_line"], self.cases["B04"]["throw_line"])
        recorded = load_json(self.out / "observations.json")
        self.assertEqual({r["case_id"] for r in recorded if "raise_site" in r}, {"B15", "B16"})

    def test_rescore_does_not_run_checker(self):
        with patch("scripts.evaluate_errorcodes.predict", side_effect=AssertionError):
            second = evaluate(self.out.parent / "again", predictions=self.out / "predictions.json")
        self.assertEqual(self.result, second)

    def test_removing_unexecuted_case_fails(self):
        self.submission["cases"].remove(self.cases["B14"])
        report = self.assess()
        self.assertEqual(report["missing"], ["B14"])
        self.assertEqual(report["overall"]["exact"]["denominator"], 21)

    def test_duplicate_case_rejected(self):
        self.submission["cases"].append(self.cases["B02"])
        with self.assertRaises(InputError):
            score(self.gold, self.submission)

    def test_bogus_case_and_missing_rule(self):
        self.submission["cases"].append({**self.cases["B04"], "case_id": "bogus"})
        rule = self.submission["rules"].pop()
        report = self.assess()
        self.assertEqual(report["extra"], ["bogus"])
        self.assertEqual(report["rule_differences"], [rule["rule_id"]])

    def test_forced_match_cannot_erase_preemption(self):
        self.cases["B03"].update(status="MATCH", branch="ISOLATED", backend="MATCH")
        self.assertEqual(self.assess()["overall"]["overclaims"], ["B03"])

    def test_match_cannot_be_reassigned_between_cases(self):
        self.cases["B03"]["case_id"], self.cases["B04"]["case_id"] = "B04", "B03"
        self.assertEqual(set(self.assess()["differences"]), {"B03", "B04"})

    def test_fault_precision_recall_and_unearned_coverage(self):
        self.cases["B08"]["status"] = "MATCH"
        self.cases["B05"]["status"] = "MISMATCH"
        report = self.assess()["overall"]
        self.assertEqual(report["missed_faults"], ["B08"])
        self.assertEqual(report["false_alarms"], ["B05"])
        self.assertEqual(report["fault_precision"]["value"], 4 / 5)
        self.assertEqual(report["fault_recall"]["value"], 4 / 5)
        self.assertEqual(report["fault_miss_rate"]["value"], 1 / 5)

    def test_no_alerts_has_no_precision(self):
        for row in self.submission["cases"]:
            row["status"] = "UNVERIFIED"
        result = self.assess()["overall"]
        self.assertIsNone(result["fault_precision"]["value"])
        self.assertEqual(result["fault_recall"]["value"], 0)

    def test_tampered_release_or_gate(self):
        self.submission["release_ready"] = True
        self.assertFalse(self.assess()["gate_ok"])
        self.submission.update(release_ready=False, gate="NEEDS_REVIEW")
        self.assertFalse(self.assess()["gate_ok"])

    def test_case_alignment_and_secondary_reasons_are_graded(self):
        self.cases["B09"]["case_expected"] = "UNKNOWN"
        self.cases["C04"]["reasons"].pop()
        report = self.assess()
        self.assertIn("case_expected", report["differences"]["B09"])
        self.assertIn("reasons", report["differences"]["C04"])

    def test_throw_line_is_checked_independently(self):
        self.cases["B03"]["throw_line"] = self.cases["B04"]["throw_line"]
        self.assertIn("throw_line", self.assess()["differences"]["B03"])
