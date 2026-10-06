"""Offline Harness and file-based agent exchange CLI."""

import argparse
import json
from pathlib import Path

from .contracts import Policy
from .input import load_json
from .runtime import run


def add_execution_options(parser):
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--policy", choices=["direct", "strict"], default="direct")
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--max-seconds", type=float, default=30.0)
    parser.add_argument("--max-retries", type=int, default=1)


def main():
    parser = argparse.ArgumentParser(description="Agent reliability lab: offline execution and agent handoff")
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run", help="run a structured synthetic task")
    runner.add_argument("task", type=Path)
    runner.add_argument("--search-record", type=Path, help="import a bounded public patent search record")
    runner.add_argument("--source-evidence", type=Path, help="verify quotes against local patent snapshots")
    add_execution_options(runner)
    prepare_cmd = commands.add_parser("prepare", help="package synthetic Markdown for an external agent")
    prepare_cmd.add_argument("source", type=Path)
    prepare_cmd.add_argument("--task-id", required=True)
    prepare_cmd.add_argument("--synthetic", action="store_true")
    prepare_cmd.add_argument("--section", action="append", default=[])
    prepare_cmd.add_argument("--max-context-chars", type=int, default=30_000)
    prepare_cmd.add_argument("--out", type=Path, required=True)
    ingest = commands.add_parser("ingest", help="validate an external proposal and generate reviewable cases")
    ingest.add_argument("request_dir", type=Path)
    ingest.add_argument("response", type=Path)
    add_execution_options(ingest)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            from .exchange import prepare
            request = prepare(args.source, args.out, args.task_id, synthetic=args.synthetic,
                              sections=args.section, max_chars=args.max_context_chars)
            print(json.dumps({"request_id": request["request_id"], "output": str(args.out),
                              "context_chars": request["context_chars"]}, ensure_ascii=False))
            return 0
        if args.command == "run" and args.source_evidence is not None and args.search_record is None:
            parser.error("--source-evidence requires --search-record")
        policy = Policy(args.policy, args.max_steps, args.max_seconds, args.max_retries)
        if args.command == "ingest":
            from .exchange import run_proposal
            result = run_proposal(args.request_dir, args.response, args.out, policy)
        elif args.search_record is not None:
            from .patent_research import run_with_search
            result = run_with_search(args.task, args.search_record, args.out, policy, evidence_path=args.source_evidence)
        else:
            result = run(load_json(args.task), args.out, policy, base_dir=args.task.parent)
    except (OSError, ValueError) as error:
        parser.exit(2, f"input/output error: {type(error).__name__}: {error}\n")
    print(json.dumps({"gate": result["gate"], "draft_status": result["draft_status"],
                      "output": str(args.out)}, ensure_ascii=False))
    return 2 if result["gate"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
