"""Regression controls for branch identity and separately commissioned checks."""
from pathlib import Path
import shutil
import tempfile
import unittest

from arl.contracts import Policy
from arl.input import load_json
from arl.runtime import run, write_json
from scripts.index_errorcodes import build


class TargetChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "sources"
        shutil.copytree(Path(__file__).resolve().parents[1] / "examples/errorcodes", self.src)
        self.service = self.src / "backend/dome.py"
        self.service.write_text('''def retire(chart):
    if chart.frozen:
        raise Reject("SKY_17")
    if chart.lens_out:
        raise Reject("SKY_17")
''')
        path = self.src / "prds/sky.md"
        path.write_text(path.read_text() + "| SKY-02 | retire | frozen | SKY_17 | 请先归还投影镜 |\n")
        facts = load_json(self.src / "facts.json")
        facts["frozen"] = {"needs": [], "prepare": "freeze", "source": "模拟冻结条件"}
        write_json(self.src / "facts.json", facts)
        self.cases = load_json(self.src / "cases.json")
        self.cases.append({"id": "TC-03", "requirement_id": "SKY-02", "expected": "SKY_17"})

    def prepare(self, check="both"):
        self.cases[0]["check"] = check
        write_json(self.src / "cases.json", self.cases)
        build(self.src, self.root / "idx", prd="sky", batch_size=1)
        self.task = load_json(self.root / "idx/tasks/0001.json")
        run(self.task, self.root / "planned")
        self.entry, = load_json(self.root / "planned/check-plan.json")
        link = {"subject": "demo", "request_id": "request"}
        self.facts = {"chart_open": True, "loan_linked": True, "lens_out": True, "frozen": False}
        self.obs = {**link, "case_id": "TC-01", "action": "retire", "basis": self.entry["basis"],
                    "before": {"state": "open", "subject": "demo", "facts": self.facts},
                    "reply": {**link, "rejected": True, "code": "SKY_17"},
                    "ui": {**link, "message": "请先归还投影镜"},
                    "after": {**link, "settled": True, "state": "open"}}
        self.task["observations"] = [self.obs]

    def check(self, gate, policy="direct"):
        path = self.root / "out"
        result = run(self.task, path, Policy(policy))
        row = next(r for r in load_json(path / "replay-checks.json") if r["case_id"] == "TC-01")
        self.assertEqual(result["gate"], gate, row)
        return row

    def test_same_code_preempted_even_across_batches(self):
        self.prepare()
        self.facts["frozen"] = True
        row = self.check("DEGRADED")
        self.assertEqual(row["branch"], "PREEMPTED")
        self.assertNotEqual(row["backend"], "MATCH")

    def test_api_only_no_ui(self):
        self.prepare("api")
        del self.obs["ui"]
        row = self.check("NEEDS_REVIEW", "strict")
        self.assertEqual((row["backend"], row["ui"]), ("MATCH", "NOT_REQUESTED"))

    def test_joint_missing_ui_retains_api(self):
        self.prepare()
        del self.obs["ui"]
        row = self.check("DEGRADED")
        self.assertEqual((row["backend"], row["ui"]), ("MATCH", "UNVERIFIED"))

    def test_isolation_requires_explicit_false(self):
        self.prepare("api")
        self.facts["frozen"] = 0
        row = self.check("DEGRADED")
        self.assertIn("PRIOR_GUARD_UNCHECKED", row["reasons"])

    def test_earlier_unparsed_logic_is_not_proof(self):
        code = self.service.read_text().replace("if chart.frozen:", "if chart.frozen and chart.other:")
        self.service.write_text(code)
        self.prepare("api")
        row = self.check("DEGRADED")
        self.assertIn("UNSUPPORTED_CONTROL_FLOW", row["reasons"])

    def test_plan_records_required_exclusion(self):
        self.prepare()
        self.assertEqual(self.entry["exclude_before"], ["frozen"])
        self.assertNotIn("frozen", [f["fact"] for f in self.entry["preparation"]])
        self.assertEqual(self.entry["target_line"], 5)
        self.assertEqual(self.check("NEEDS_REVIEW")["branch"], "ISOLATED")

    def test_exclusion_source_invalidates_later_guard(self):
        self.prepare()
        facts = load_json(self.src / "facts.json")
        facts["frozen"]["source"] += " v2"
        write_json(self.src / "facts.json", facts)
        report = build(self.src, self.root / "changed", previous=self.root / "idx", delta=True, prd="sky")
        self.assertEqual(report["selected"], ["SKY-01", "SKY-02"])

    def test_preempted_with_different_code_is_not_a_target_defect(self):
        self.prepare()
        self.facts["frozen"] = True
        self.obs["reply"]["code"] = "FIRST"
        self.obs["ui"]["message"] = "被冻结"
        row = self.check("DEGRADED")
        self.assertEqual(row["reasons"], ["PRIOR_GUARD_ACTIVE"])

    def site(self):
        rule, = self.task["rules"]
        return {"subject": "demo", "action": "retire", "request_id": "request", "line": 5,
                "source_sha": rule["sources"]["backend/dome.py"]}

    def test_trace_is_bound_to_subject_request_build_and_action(self):
        self.prepare("api")
        for field in ("subject", "action", "request_id", "source_sha"):
            with self.subTest(field=field):
                self.obs["raise_site"] = {**self.site(), field: "other"}
                self.assertEqual(self.check("DEGRADED")["reasons"], ["UNBOUND_THROW_SITE"])
                (self.root / "out").rename(self.root / field)

    def test_contradictory_runtime_site_requires_review(self):
        self.prepare()
        self.obs["raise_site"] = self.site()
        self.facts["frozen"] = True
        self.assertEqual(self.check("DEGRADED")["branch"], "CONFLICT")

    def test_api_only_no_frontend_file(self):
        (self.src / "frontend/dome.json").unlink()
        self.prepare("api")
        del self.obs["ui"]
        self.assertEqual(self.check("NEEDS_REVIEW", "strict")["backend"], "MATCH")

    def test_missing_ui_does_not_hide_api_error(self):
        self.prepare()
        del self.obs["ui"]
        self.obs["reply"]["code"] = "OTHER"
        row = self.check("BLOCKED")
        self.assertEqual((row["backend"], row["ui"]), ("MISMATCH", "UNVERIFIED"))

    def test_ui_only_no_backend_source_or_response(self):
        self.service.unlink()
        self.cases[0]["expected_message"] = "请先归还投影镜"
        del self.cases[0]["expected"]
        self.prepare("ui")
        del self.obs["reply"]
        row = self.check("NEEDS_REVIEW", "strict")
        self.assertEqual((row["backend"], row["ui"]), ("NOT_REQUESTED", "MATCH"))

    def test_scope_change_invalidates_old_observation(self):
        self.prepare("both")
        self.task["generated_cases"][0]["check"] = "api"
        del self.obs["ui"]
        self.assertEqual(self.check("DEGRADED")["reasons"], ["STALE_OR_UNBOUND"])

    def test_attempt_cannot_be_relabelled_for_a_sibling(self):
        self.cases.append({**self.cases[0], "id": "SIBLING"})
        self.prepare("api")
        self.obs["basis"] = self.entry["bindings"]["SIBLING"]
        self.assertEqual(self.check("DEGRADED")["reasons"], ["STALE_OR_UNBOUND"])

    def test_case_scope_error_is_not_silently_downgraded(self):
        self.prepare("both")
        self.task["generated_cases"][0]["check"] = "ap1"
        result = run(self.task, self.root / "invalid")
        self.assertEqual(result["gate"], "BLOCKED")
