# Working rules

- Keep examples synthetic and independently invented. Do not copy employer documents, code, templates, internal business rules, endpoints, logs, or unpublished patent ideas, even with identifiers renamed.
- One shared Harness; Direct/Strict are policies, domain adapters remain independent.
- Unknown requirements stay explicit; never manufacture expected outcomes or mark drafts release-ready.
- Keep the reference implementation offline and Python-standard-library-only until a concrete task calls for a new adapter.
- Before delivery run `python scripts/verify.py`, check docs and examples, and report actual validation limits.
- User authorized direct integration into main after validation; do not open new PRs for this project. Never change repository visibility without explicit instruction.
- DeepSeek Harness is a design reference, not a runtime host or dependency. Keep tool contracts, logs and lifecycle under the project Harness; no nested agent loop. Tool execution status and domain quality gates are distinct.
- After each completed batch, update `docs/roadmap.md` with actual completion evidence, verification limits, blockers and the next concrete task with acceptance criteria; include the next step in the delivery summary.
