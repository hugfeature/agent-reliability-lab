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
    runner.add_argument("--scope-sha256", help="UI scope digest retained before exploration")
    add_execution_options(runner)
    register = commands.add_parser("plan-ui", help="register UI scope without starting an executor")
    register.add_argument("task", type=Path)
    add_execution_options(register)
    audit = commands.add_parser("audit-ui", help="recompute sealed synthetic UI evidence without running a browser")
    audit.add_argument("bundle", type=Path)
    audit.add_argument("--run-id", required=True, help="original run identity from the supervisor")
    audit.add_argument("--receipt-sha256", help="digest independently retained by the supervisor")
    audit.add_argument("--scope-sha256", help="original scope digest from plan-ui")
    add_execution_options(audit)
    comparison = commands.add_parser("compare-ui", help="compare two independently captured UI runs")
    for name in ("first", "second"):
        comparison.add_argument("--" + name, nargs=4, required=True,
                                metavar=("BUNDLE", "RUN_ID", "SCOPE_SHA256", "RECEIPT_SHA256"))
    add_execution_options(comparison)
    catalog_cmd = commands.add_parser("catalog-ui", help="read-only Books to Scrape control experiment")
    mode = catalog_cmd.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow-network", action="store_true", help="read a fixed public demo website")
    mode.add_argument("--replay", type=Path, help="offline review of a prior catalogue run")
    catalog_cmd.add_argument("--run-id")
    catalog_cmd.add_argument("--receipt-sha256")
    add_execution_options(catalog_cmd)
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
    tool_cmd = commands.add_parser("tools", help="project-owned bounded tools; no model host required")
    actions = tool_cmd.add_subparsers(dest="tool_action", required=True)
    actions.add_parser("list", help="print versioned input/output contracts")
    execute = actions.add_parser("run", help="execute one tool request or a sequential request list")
    execute.add_argument("request", type=Path)
    execute.add_argument("--out", type=Path, required=True)
    execute.add_argument("--max-calls", type=int, default=12)
    execute.add_argument("--max-seconds", type=float, default=30.0)
    execute.add_argument("--allow-network", action="store_true")
    execute.add_argument("--allow-tool", action="append", default=None, help="restrict tool scope (repeatable)")
    inspect = actions.add_parser("inspect", help="derive states from saved events; never reexecute")
    inspect.add_argument("directory", type=Path)
    from .domains import optimistic_lock
    optimistic_lock.add_cli(commands, add_execution_options)
    args = parser.parse_args()
    try:
        if args.command == "tools":
            from .tools import catalog
            from .runtime import ToolSession, inspect_session
            from .execution import MAX_INPUT, strict_json
            if args.tool_action == "list":
                print(json.dumps([t.contract() for t in catalog().values()], ensure_ascii=False, indent=2))
                return 0
            if args.tool_action == "inspect":
                print(json.dumps(inspect_session(args.directory), ensure_ascii=False))
                return 0
            with args.request.open('rb') as source:
                raw = source.read(MAX_INPUT + 1)
            if len(raw) > MAX_INPUT:
                raise ValueError('request file exceeds byte budget')
            requests = strict_json(raw)
            requests = requests if isinstance(requests, list) else [requests]
            if not 1 <= len(requests) <= args.max_calls:
                raise ValueError('request list exceeds call budget')
            results = []
            with ToolSession(args.out, max_calls=args.max_calls, max_seconds=args.max_seconds,
                             allow_network=args.allow_network, allowed_tools=args.allow_tool) as session:
                for request in requests:
                    results.append(session.invoke(request))
            print(json.dumps({'output': str(args.out), 'calls': [
                {'call_id': r['call_id'], 'status': r['status'],
                 'gate': (r['result'] or {}).get('gate')} for r in results]}, ensure_ascii=False))
            return 2 if any(r['status'] != 'COMPLETED' or (r['result'] or {}).get('gate') == 'BLOCKED'
                            for r in results) else 0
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
        if args.command == "plan-ui" or (args.command == "run" and args.scope_sha256 is not None):
            from .domains.ui_acceptance import register, stages
            if args.command == "run" and args.search_record is not None:
                parser.error("--scope-sha256 cannot be combined with patent search")
            task = load_json(args.task)
            if args.command == "plan-ui":
                result = register(task, args.out, policy, args.task.parent)
            else:
                result = run(task, args.out, policy, stages=stages(args.scope_sha256),
                             base_dir=args.task.parent)
        elif args.command == "compare-ui":
            from .acceptance.reproduction import compare
            result = compare(args.first, args.second, args.out, policy)
        elif args.command == "catalog-ui":
            from .acceptance.catalog import execute
            result = execute(args.out, policy, allow_network=args.allow_network, replay=args.replay,
                             run_id=args.run_id, receipt_sha256=args.receipt_sha256)
        elif args.command == "locks":
            result = optimistic_lock.execute(args, policy)
        elif args.command == "audit-ui":
            from .domains.ui_acceptance import replay
            result = replay(args.bundle, args.run_id, args.out, policy,
                            args.receipt_sha256, args.scope_sha256)
        elif args.command == "ingest":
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
