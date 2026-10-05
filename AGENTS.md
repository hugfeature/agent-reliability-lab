# Working rules

- Keep examples synthetic and independently invented. Do not copy employer documents, code, templates, internal business rules, endpoints, logs, or unpublished patent ideas, even with identifiers renamed.
- One shared Harness; Direct/Strict are policies, domain adapters remain independent.
- Unknown requirements stay explicit; never manufacture expected outcomes or mark drafts release-ready.
- Keep the reference implementation offline and Python-standard-library-only until a concrete task calls for a new adapter.
- Before delivery run `python scripts/verify.py`, check docs and examples, and report actual validation limits.
- Do not merge a PR or change repository visibility without an explicit user instruction.
