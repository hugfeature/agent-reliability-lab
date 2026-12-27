"""Synthetic controls for dispatch, exception translation and observation binding."""
import shutil
import tempfile
import unittest
from pathlib import Path

from arl.contracts import InputError, Policy
from arl.input import load_json
from arl.runtime import run, write_json
from scripts.demo_error_boundaries import SOURCE, call_service, demo
from scripts.index_errorcodes import build
from scripts.run_errorcodes import execute


class ErrorBoundaries(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "source"
        shutil.copytree(SOURCE, self.src)
        self.index = self.root / "index"
        build(self.src, self.index)
        self.task = load_json(self.index / "tasks/0001.json")
        run(self.task, self.root / "planning")
        entry, = load_json(self.root / "planning/check-plan.json")
        self.binding = {"basis": entry["basis"], "case_id": "TC-SEAL"}
        self.mapping = self.src / "backend/rack.codes.json"

    def local(self):
        link = {"subject": "A", "attempt_id": "click-1"}
        return {**self.binding, **link, "action": "seal", "channel": "frontend",
                "before": {"subject": "A", "state": "open", "facts": {"occupied": True}},
                "after": {**link, "state": "open", "settled": True},
                "ui": {**link, "intercepted": True, "message": "请先取出彩片"},
                "dispatch": {**link, "action": "seal", "complete": True, "requests": []}}

    def check(self, obs, gate, *, policy="direct", target="out"):
        self.task["observations"] = [obs]
        path = self.root / target
        result = run(self.task, path, Policy(policy))
        self.assertEqual(result["gate"], gate, result)
        self.assertFalse(result["release_ready"])
        return load_json(path / "replay-checks.json")[0]

    def test_service_controls(self):
        for mode, gate, why in [
                ("mapped", "NEEDS_REVIEW", []), ("unknown", "DEGRADED", ["UNRESOLVED_TRANSLATION"]),
                ("missing-field", "DEGRADED", ["UNKNOWN_CODE"]), ("dropped", "BLOCKED", ["CODE_DROPPED"])]:
            with self.subTest(mode=mode):
                outcome = demo(self.root / mode, mode)
                self.assertEqual(outcome["status"], "COMPLETED")
                result = outcome["result"]
                self.assertEqual(result["gate"], gate)
                row, = result["artifacts"]["replay-checks"]
                self.assertEqual(row["reasons"], why)
                self.assertEqual(row["ui"], "MATCH")

    def test_missing_table_is_unknown(self):
        self.mapping.unlink()
        edited = self.root / "new"
        report = build(self.src, edited, previous=self.index, delta=True)
        self.assertEqual(report["selected"], ["TRAY-01"])
        result = execute(edited, self.root / "checked")
        self.assertEqual(result["static"], {"UNKNOWN": 1})

    def test_mapping_only_edit_invalidates_old_observation(self):
        write_json(self.mapping, {"TRAY_OCCUPIED": {"public": "OTHER", "source": "v2"}})
        report = build(self.src, self.root / "changed", previous=self.index, delta=True)
        self.assertEqual(report["parsed"], 1)
        self.task = load_json(self.root / "changed/tasks/0001.json")
        row = self.check({**call_service("mapped"), **self.binding}, "BLOCKED")
        self.assertEqual(row["reasons"], ["STALE_OR_UNBOUND"])
        static, = load_json(self.root / "out/static-checks.json")
        self.assertEqual(static["reasons"], ["TRANSLATION_DIFF"])

    def test_page_only_edit_invalidates_plan(self):
        path = self.src / "frontend/tray.html"
        path.write_text(path.read_text() + "\n<!-- edit -->")
        report = build(self.src, self.root / "changed", previous=self.index, delta=True)
        self.assertEqual(report["selected"], ["TRAY-01"])

    def test_unattributed_translation_is_rejected(self):
        write_json(self.mapping, {"TRAY_OCCUPIED": {"public": "DISPLAY_09", "source": ""}})
        with self.assertRaises(InputError):
            build(self.src, self.root / "bad")

    def test_wrong_guard_binding(self):
        self.task["rules"][0]["translation"]["internal"] = "OTHER"
        result = run(self.task, self.root / "bad")
        self.assertEqual(result["findings"][0]["code"], "EXECUTION_BLOCKED")

    def test_external_match_cannot_hide_wrong_internal_code(self):
        obs = {**call_service("mapped"), **self.binding}
        obs["reply"]["internal_code"] = "OTHER"
        self.assertIn("INTERNAL_CODE_DIFF", self.check(obs, "BLOCKED")["reasons"])

    def test_missing_internal_code_keeps_gap(self):
        obs = {**call_service("mapped"), **self.binding}
        del obs["reply"]["internal_code"]
        self.assertEqual(self.check(obs, "DEGRADED")["backend"], "UNVERIFIED")

    def test_local_message_does_not_credit_backend(self):
        row = self.check(self.local(), "DEGRADED")
        self.assertEqual((row["backend"], row["ui"]), ("NOT_RUN", "MATCH"))
        strict = self.check(self.local(), "BLOCKED", policy="strict", target="strict")
        self.assertEqual(strict["status"], "UNVERIFIED")

    def test_incomplete_dispatch_trace_is_not_zero_requests(self):
        obs = self.local()
        obs["dispatch"]["complete"] = False
        self.assertEqual(self.check(obs, "DEGRADED")["backend"], "UNVERIFIED")

    def test_wrong_message_blocks_even_with_no_request(self):
        obs = self.local()
        obs["ui"]["message"] = "wrong"
        row = self.check(obs, "BLOCKED")
        self.assertEqual((row["backend"], row["ui"]), ("NOT_RUN", "MISMATCH"))

    def test_request_despite_correct_message(self):
        obs = self.local()
        obs["dispatch"]["requests"].append({"method": "POST"})
        row = self.check(obs, "BLOCKED")
        self.assertEqual(row["reasons"], ["REQUEST_DESPITE_INTERCEPT"])
        self.assertEqual(row["backend"], "UNVERIFIED")

    def test_fabricated_local_response_is_not_accepted(self):
        obs = self.local()
        obs["reply"] = {"code": "DISPLAY_09"}
        self.assertEqual(self.check(obs, "BLOCKED")["reasons"], ["CONFLICTING_DISPATCH"])

    def test_misbound_trace_is_inconclusive(self):
        obs = self.local()
        obs["dispatch"]["attempt_id"] = "different"
        self.assertEqual(self.check(obs, "DEGRADED")["reasons"], ["CROSS_RECORD"])

    def test_frontend_replay_in_batch(self):
        write_json(self.root / "click.json", [self.local()])
        result = execute(self.index, self.root / "run", observations=self.root / "click.json")
        self.assertEqual(result["backend"], {"NOT_RUN": 1})
        self.assertEqual(result["ui"], {"MATCH": 1})
        self.assertEqual(result["gate"], "DEGRADED")
