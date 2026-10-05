"""python -m arl run <synthetic-task.json> --out <new-directory>."""

import argparse
import json
from pathlib import Path

from .contracts import Policy
from .runtime import run


def main():
    parser = argparse.ArgumentParser(description="Offline agent reliability lab")
    parser.add_argument("command", choices=["run"])
    parser.add_argument("task", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--policy", choices=["direct", "strict"], default="direct")
    parser.add_argument("--max-steps", type=int, default=12)
    parser.add_argument("--max-seconds", type=float, default=30.0)
    parser.add_argument("--max-retries", type=int, default=1)
    args = parser.parse_args()
    try:
        policy = Policy(args.policy, args.max_steps, args.max_seconds, args.max_retries)
        task = json.loads(args.task.read_text(encoding="utf-8"))
        result = run(task, args.out, policy)
    except (OSError, ValueError) as error:
        parser.exit(2, f"input/output error: {type(error).__name__}\n")
    print(json.dumps({"gate": result["gate"], "draft_status": result["draft_status"],
                      "output": str(args.out)}, ensure_ascii=False))
    return 2 if result["gate"] == "BLOCKED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
