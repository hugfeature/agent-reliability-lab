"""Synthetic integration, mutation tests and independent inventory checks."""
import copy
from pathlib import Path
import shutil
import tempfile
import unittest

from arl.contracts import InputError, Policy
from arl.domains.errorcodes import stages
from arl.errorcode_sources import closure, guards
from arl.input import load_json
from arl.runtime import run, write_json
from scripts.benchmark_errorcodes import benchmark
from scripts.demo_errorcodes import SOURCE, demo, exercise
from scripts.index_errorcodes import build
from scripts.run_errorcodes import execute


class ErrorChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "src"
        shutil.copytree(SOURCE, self.src)
        self.index = self.root / "base"
        build(self.src, self.index, prd="sky")
        self.task = load_json(self.index / "tasks/0001.json")
        self.target = self.root / "result"

    def observed(self):
        run(self.task, self.root / "plan")
        entry, = load_json(self.root / "plan/check-plan.json")
        obs, _ = exercise(entry, "match")
        self.task["observations"] = [obs]
        return obs

    def check(self, gate, code=None, policy="direct", **kwargs):
        result = run(self.task, self.target, Policy(policy), **kwargs)
        self.assertEqual(result["gate"], gate, result)
        self.assertFalse(result["release_ready"])
        if code:
            self.assertIn(code, [f["code"] for f in result["findings"]])
        return result

    def test_planning_preserves_no_observation(self):
        self.check("DEGRADED", "REPLAY_NOT_RUN")
        entry, = load_json(self.target / "check-plan.json")
        self.assertEqual([s["fact"] for s in entry["preparation"]],
                         ["chart_open", "loan_linked", "lens_out"])
        self.assertEqual(load_json(self.target / "reconciliation.json")["replay"], {"NOT_RUN": 1})

    def test_unknown_blocks_strict(self):
        self.check("BLOCKED", "REPLAY_NOT_RUN", "strict")

    def test_no_code_in_prd_is_never_inferred(self):
        path = self.src / "prds/sky.md"
        path.write_text(path.read_text().replace("SKY_17", "?"))
        build(self.src, self.root / "other", module="exhibition")
        self.task = load_json(self.root / "other/tasks/0001.json")
        self.observed()
        self.check("DEGRADED", "UNKNOWN_CODE")
        self.assertIsNone(load_json(self.target / "static-checks.json")[0]["expected"][0])
        self.assertEqual(load_json(self.target / "replay-checks.json")[0]["status"], "UNVERIFIED")

    def test_prd_quote_disagrees(self):
        self.task["rules"][0]["code"] = "FAKE"
        self.check("BLOCKED", "EXECUTION_BLOCKED")

    def test_changed_backend_and_frontend_are_separate(self):
        service = self.src / "backend/dome.py"
        service.write_text(service.read_text().replace("SKY_17", "WRONG"))
        write_json(self.src / "frontend/dome.json", {"SKY_17": "wrong label"})
        build(self.src, self.root / "edited", previous=self.index, delta=True, prd="sky")
        self.task = load_json(self.root / "edited/tasks/0001.json")
        result = self.check("BLOCKED", "BACKEND_CODE_DIFF")
        self.assertTrue(any(f["code"] == "UI_MESSAGE_DIFF" for f in result["findings"]))

    def test_code_is_parsed_not_executed(self):
        self.assertEqual(guards('raise RuntimeError("do not run")'), [])
        self.assertEqual(guards('def f(x):\n    if x.a and x.b: raise Reject("X")'), [])

    def test_guard_changed_but_code_still_present(self):
        p = self.src / "backend/dome.py"
        p.write_text(p.read_text().replace("chart.lens_out", "chart.locked"))
        impact = build(self.src, self.root / "drift", service="dome")
        self.assertEqual(impact["catalog_issues"], ["UNMAPPED_GUARD dome/retire/locked"])
        self.task = load_json(self.root / "drift/tasks/0001.json")
        self.check("DEGRADED", "NO_SUPPORTED_GUARD")

    def test_duplicate_guard_is_ambiguous(self):
        self.task["rules"][0]["guards"] *= 2
        self.check("DEGRADED", "AMBIGUOUS_GUARD")

    def test_orphan_and_missing_generated_case(self):
        write_json(self.src / "cases.json", [{"id": "X", "requirement_id": "LOST", "expected": "X"}])
        report = build(self.src, self.root / "x", prd="sky")
        self.assertIn("UNMAPPED_CASE LOST", report["catalog_issues"])
        self.task = load_json(self.root / "x/tasks/0001.json")
        self.check("DEGRADED", "NO_GENERATED_CASE")
        self.assertEqual(load_json(self.target / "reconciliation.json")["missing_cases_for"], ["SKY-01"])
        self.assertEqual(execute(self.root / "x", self.root / "all")["gate"], "BLOCKED")

    def test_wrong_case_does_not_become_oracle(self):
        self.task["generated_cases"][0]["expected"] = "WRONG"
        self.observed()
        self.check("BLOCKED", "CASE_EXPECTED_MISMATCH")
        self.assertEqual(load_json(self.target / "replay-checks.json")[0]["status"], "MATCH")

    def test_multiple_cases_no_silent_omission(self):
        self.task["generated_cases"].append({**self.task["generated_cases"][0], "id": "TC-03"})
        self.observed()
        self.check("DEGRADED", "REPLAY_NOT_RUN")
        self.assertEqual(load_json(self.target / "reconciliation.json")["replay"], {"MATCH": 1, "NOT_RUN": 1})

    def test_deleting_an_output_row_is_caught(self):
        pipeline = stages()
        pipeline.insert(-1, ("Delete", lambda s: s.artifacts["replay-checks"].clear()))
        self.check("BLOCKED", "EXECUTION_BLOCKED", stages=pipeline)

    def test_duplicate_request_evidence_rejected(self):
        self.task["generated_cases"].append({**self.task["generated_cases"][0], "id": "TC-03"})
        obs = self.observed()
        self.task["observations"].append({**obs, "case_id": "TC-03"})
        self.check("BLOCKED", "EXECUTION_BLOCKED")

    def test_observation_from_wrong_case_rejected(self):
        self.observed()["case_id"] = "TC-404"
        self.check("BLOCKED", "EXECUTION_BLOCKED")

    def test_previous_evidence_invalid_after_fact_edit(self):
        self.observed()
        self.task["facts"]["chart_open"]["source"] += " v2"
        self.check("DEGRADED", "REPLAY_UNVERIFIED")

    def test_incomplete_or_misbound_receipts_never_match(self):
        obs = self.observed()
        mutations = [("ui", "request_id", "other"), ("reply", "subject", "other"),
                     ("after", "settled", False), ("before", "facts", {"lens_out": True}),
                     ("after", "subject", "other"), ("reply", "rejected", 1)]
        for i, (part, field, value) in enumerate(mutations):
            with self.subTest(field=field):
                candidate = copy.deepcopy(obs)
                candidate[part][field] = value
                self.task["observations"] = [candidate]
                self.target = self.root / f"mutate-{i}"
                self.check("DEGRADED", "REPLAY_NOT_READY" if field == "facts" else "REPLAY_UNVERIFIED")

    def test_injected_runtime_faults(self):
        obs = self.observed()
        for i, (part, key, value) in enumerate([
                ("reply", "code", "OTHER"), ("reply", "rejected", False),
                ("ui", "message", "other"), ("after", "state", "changed")]):
            with self.subTest(key=key):
                candidate = copy.deepcopy(obs)
                candidate[part][key] = value
                self.task["observations"] = [candidate]
                self.target = self.root / f"fault-{i}"
                self.check("BLOCKED", "REPLAY_MISMATCH")

    def test_local_demo_uses_managed_worker_and_preserves_gate(self):
        for scenario, policy, gate in [("match", "strict", "NEEDS_REVIEW"),
                                       ("wrong-code", "direct", "BLOCKED"),
                                       ("changed-state", "strict", "BLOCKED"),
                                       ("returned", "direct", "DEGRADED"),
                                       ("returned", "strict", "BLOCKED")]:
            path = self.root / (scenario + policy)
            outcome = demo(path, scenario, policy)
            self.assertEqual(outcome["status"], "COMPLETED")
            self.assertEqual(outcome["result"]["gate"], gate)
            self.assertEqual(load_json(path / "preparation.json")["dispatched"], scenario != "returned")
            self.assertIn("errorcodes.md", load_json(path / "session/check/domain/manifest.json")["files"])
            self.assertFalse(outcome["result"]["artifacts"]["reconciliation"]["live_execution_verified"])

    def test_transitive_invalidation_is_selective(self):
        facts = load_json(self.src / "facts.json")
        facts["chart_open"]["source"] += " new"
        write_json(self.src / "facts.json", facts)
        report = build(self.src, self.root / "diff", previous=self.index, delta=True, prd="sky")
        self.assertEqual(report["selected"], ["SKY-01"])
        self.assertEqual(report["unchanged_excluded"], 0)
        self.assertEqual(report["parsed"], 1)

    def test_expanding_scope_includes_previously_unselected_rules(self):
        report = build(self.src, self.root / "all", previous=self.index, delta=True)
        self.assertEqual(report["selected"], ["INK-01"])
        self.assertEqual(report["unchanged_excluded"], 1)

    def test_shared_prerequisite_once(self):
        facts = self.task["facts"]
        facts["lens_out"]["needs"].append("chart_open")
        self.assertEqual(closure("lens_out", facts), ["chart_open", "loan_linked", "lens_out"])

    def test_cycle_or_missing_dependency_blocks(self):
        self.task["facts"]["chart_open"]["needs"] = ["lens_out"]
        self.check("BLOCKED", "EXECUTION_BLOCKED")
        self.target = self.root / "missing"
        del self.task["facts"]["chart_open"]
        self.check("BLOCKED", "EXECUTION_BLOCKED")

    def test_deleted_rule_cannot_disappear_as_unchanged(self):
        (self.src / "prds/sky.md").write_text("# unstructured\n")
        impact = build(self.src, self.root / "gone", previous=self.index, delta=True)
        self.assertIn("REMOVED_RULE SKY-01", impact["catalog_issues"])
        self.assertIn("NO_RULE_TABLE sky", impact["catalog_issues"])
        self.assertEqual(execute(self.root / "gone", self.target)["gate"], "BLOCKED")

    def test_corrupt_index_rejected(self):
        write_json(self.index / "index.json", {})
        with self.assertRaises(InputError):
            build(self.src, self.root / "new", previous=self.index)
        with self.assertRaises(InputError):
            execute(self.index, self.target)

    def test_disappearing_batch_rejected(self):
        report = load_json(self.index / "impact.json")
        report["batches"] = []
        write_json(self.index / "impact.json", report)
        with self.assertRaises(InputError):
            execute(self.index, self.target)

    def test_untrusted_catalog_rejected(self):
        write_json(self.src / "catalog.json", {"data_origin": "real"})
        with self.assertRaises(InputError):
            build(self.src, self.target)

    def test_path_traversal_rejected(self):
        catalog = load_json(self.src / "catalog.json")
        catalog["documents"][0]["id"] = "../other"
        write_json(self.src / "catalog.json", catalog)
        with self.assertRaises(InputError):
            build(self.src, self.target)

    def test_resume_rechecks_missing_or_corrupt_batches(self):
        build(self.src, self.root / "two", batch_size=1)
        execute(self.root / "two", self.target)
        write_json(self.target / "0002/static-checks.json", [])
        result = execute(self.root / "two", self.root / "again", resume_from=self.target)
        self.assertEqual([b["reused"] for b in result["batches"]], [True, False])
        result = execute(self.root / "two", self.root / "strict", policy="strict", resume_from=self.target)
        self.assertFalse(any(b["reused"] for b in result["batches"]))
        self.assertEqual(result["gate"], "BLOCKED")

    def test_changed_observations_invalidate_resume(self):
        execute(self.index, self.target)
        self.observed()
        write_json(self.root / "receipts.json", self.task["observations"])
        result = execute(self.index, self.root / "again", observations=self.root / "receipts.json",
                         resume_from=self.target)
        self.assertFalse(result["batches"][0]["reused"])
        self.assertEqual(result["replay"], {"MATCH": 1})

    def test_small_load_probe(self):
        report = benchmark(self.root / "benchmark", 101)
        self.assertEqual([r["selected"] for r in report], [101, 0, 1])
        self.assertEqual([r["batches"] for r in report], [3, 0, 1])


if __name__ == "__main__":
    unittest.main()
