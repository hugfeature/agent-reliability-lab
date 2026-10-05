import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from arl.contracts import InputError, Policy
from arl.exchange import build_request, markdown_chunks, prepare, run_proposal
from arl.input import load_json, read_text
from arl.report import plain

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples/markdown/requirements.md"
RESPONSE = ROOT / "examples/markdown/response.json"


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.request_dir = self.root / "request"
        self.output = self.root / "result"
        self.request = prepare(SOURCE, self.request_dir, "markdown-demo", synthetic=True)
        self.response = load_json(RESPONSE)

    def execute(self, response=None, policy="direct"):
        path = self.root / "response.json"
        path.write_text(json.dumps(self.response if response is None else response, ensure_ascii=False))
        return run_proposal(self.request_dir, path, self.output, Policy(policy))

    def artifact(self, name):
        return load_json(self.output / name)

    def test_markdown_to_reviewable_cases(self):
        result = self.execute()
        self.assertEqual(result["gate"], "DEGRADED")
        self.assertEqual(result["task_id"], "markdown-demo")
        self.assertEqual(result["execution_mode"], "proposal_validation")
        self.assertEqual(len(self.artifact("cases.json")), 11)
        self.assertEqual(len(self.artifact("source-coverage.json")), 4)
        self.assertEqual(self.artifact("proposal-audit.json")["external_usage"], "NOT_OBSERVED")
        self.assertEqual(len(self.artifact("proposal-audit.json")["response_sha256"]), 64)
        self.assertIn("待澄清", (self.output / "review.md").read_text())

    def test_markdown_gap_strict_blocks(self):
        self.assertEqual(self.execute(policy="strict")["gate"], "BLOCKED")

    def test_request_id_binds_response(self):
        self.response["request_id"] = "stale-request"
        self.assertEqual(self.execute()["gate"], "BLOCKED")
        self.assertEqual(self.artifact("proposal-audit.json")["status"], "REJECTED")
        self.assertFalse((self.output / "cases.json").exists())

    def test_fabricated_quote_rejected(self):
        self.response["requirements"][0]["evidence"][0]["quote"] = "上限为100"
        self.assertEqual(self.execute()["gate"], "BLOCKED")

    def test_foreign_source_rejected(self):
        self.response["requirements"][0]["evidence"][0]["source_ref"] = "https://example.invalid"
        self.assertEqual(self.execute()["gate"], "BLOCKED")

    def test_unmapped_paragraph_is_exposed(self):
        self.response["requirements"].pop()
        result = self.execute()
        self.assertEqual(result["gate"], "DEGRADED")
        self.assertIn("UNMAPPED_SOURCE", [f["code"] for f in result["findings"]])

    def test_unmapped_paragraph_blocks_strict(self):
        self.response["requirements"].pop()
        self.assertEqual(self.execute(policy="strict")["gate"], "BLOCKED")

    def test_source_snapshot_tamper_detected(self):
        (self.request_dir / "source.md").write_text("# Changed\n\nDifferent content.")
        self.assertEqual(self.execute()["gate"], "BLOCKED")

    def test_request_chunk_tamper_detected(self):
        self.request["source_chunks"][0]["text"] = "Changed"
        (self.request_dir / "request.json").write_text(json.dumps(self.request))
        self.assertEqual(self.execute()["gate"], "BLOCKED")

    def test_agent_cannot_set_policy_or_release(self):
        self.response["release_ready"] = True
        result = self.execute()
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertFalse(result["release_ready"])

    def test_malformed_response_still_has_failure_evidence(self):
        path = self.root / "bad.json"
        path.write_text("```json\n{}\n```")
        result = run_proposal(self.request_dir, path, self.output)
        self.assertEqual(result["gate"], "BLOCKED")
        self.assertTrue((self.output / "events.jsonl").exists())
        self.assertTrue((self.output / "manifest.json").exists())

    def test_sections_select_context_explicitly(self):
        request = build_request(read_text(SOURCE), "selected", ["状态规则", "权限规则"])
        self.assertEqual(len(request["source_chunks"]), 2)
        self.assertNotIn("数量", json.dumps(request["source_chunks"], ensure_ascii=False))

    def test_selected_context_cannot_import_other_sections(self):
        request_dir = self.root / "narrow"
        request = prepare(SOURCE, request_dir, "narrow", synthetic=True, sections=["状态规则"])
        self.response["request_id"] = request["request_id"]
        self.request_dir = request_dir
        self.assertEqual(self.execute()["gate"], "BLOCKED")

    def test_duplicate_heading_is_ambiguous(self):
        with self.assertRaises(InputError):
            build_request("# A\n\none\n\n# A\n\ntwo", "t", ["A"])

    def test_unknown_heading_rejected(self):
        with self.assertRaises(InputError):
            build_request(read_text(SOURCE), "t", ["不存在"])

    def test_fenced_headings_do_not_change_scope(self):
        chunks, headings = markdown_chunks("# A\n\n```text\n# Hidden\n```\n\n# B\n\nend")
        self.assertEqual(headings, ["A", "B"])
        self.assertEqual(chunks[0]["sections"], ["A"])

    def test_context_budget_includes_metadata(self):
        with self.assertRaises(InputError):
            build_request("# " + "a" * 1000 + "\n\nx", "t", max_chars=100)

    def test_context_never_silently_truncated(self):
        with self.assertRaises(InputError):
            build_request(read_text(SOURCE), "t", max_chars=10)

    def test_explicit_synthetic_declaration_required(self):
        with self.assertRaises(InputError):
            prepare(SOURCE, self.root / "undeclared", "t")
        self.assertFalse((self.root / "undeclared").exists())

    def test_empty_selected_context_rejected(self):
        with self.assertRaises(InputError):
            build_request("# Empty\n", "t")

    def test_json_duplicate_key_and_nonfinite_rejected(self):
        for index, text in enumerate(['{"x":1,"x":2}', '{"x":NaN}', '{"x":1e999}']):
            path = self.root / f"invalid-{index}.json"
            path.write_text(text)
            with self.assertRaises(InputError):
                load_json(path)

    def test_input_byte_limit(self):
        with self.assertRaises(InputError):
            read_text(SOURCE, limit=5)

    def test_source_newlines_are_normalized(self):
        path = self.root / "windows.md"
        path.write_bytes(SOURCE.read_bytes().replace(b"\n", b"\r\n"))
        other = prepare(path, self.root / "windows-request", "markdown-demo", synthetic=True)
        self.assertEqual(other["request_id"], self.request["request_id"])

    def test_readable_report_escapes_markup(self):
        escaped = plain('<script>alert(1)</script> [click](https://example.invalid)')
        self.assertNotIn("<script>", escaped)
        self.assertIn("\\[click\\]", escaped)

    def test_cli_prepare_and_ingest(self):
        request_dir, output = self.root / "cli-request", self.root / "cli-result"
        first = subprocess.run([sys.executable, "-m", "arl", "prepare", str(SOURCE),
            "--task-id", "markdown-demo", "--synthetic", "--out", str(request_dir)],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = subprocess.run([sys.executable, "-m", "arl", "ingest", str(request_dir),
            str(RESPONSE), "--out", str(output)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue((output / "review.md").exists())


if __name__ == "__main__":
    unittest.main()
