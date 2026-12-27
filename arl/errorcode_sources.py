"""Bounded, local compilation of an explicitly synthetic source tree.

Only the documented Markdown table, Python guard and JSON map dialects are
supported. Source files are parsed as data, never imported or executed.
"""
import ast
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .contracts import InputError, require
from .input import parse_json, read_text

FORMAT = "errorcode-index-v3"
MAX_FILES = 10000
MAX_FILE = 1024 * 1024
MAX_TOTAL = 64 * MAX_FILE
MAX_DEPTH = 24
MAX_FACTS = 128


def digest(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ident(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", value),
            "invalid error-check identifier")
    return value


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def table(text):
    """Deliberately reject ambiguous rows. '?' is an explicitly unknown value."""
    result = []
    columns = ["rule", "action", "fact", "code", "message"]
    header = False
    for line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip().startswith("|"):
            continue
        require(raw.strip().endswith("|"), f"incomplete table row at {line}")
        cells = [c.strip() for c in raw.strip()[1:-1].split("|")]
        if cells == columns:
            header = True
            continue
        require(header and len(cells) == len(columns), f"unsupported table at {line}")
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
            continue
        rule, action, fact, code, message = cells
        require(nonempty(message), "use ? for unknown message")
        result.append({"id": ident(rule), "action": ident(action), "fact": ident(fact),
                       "code": None if code == "?" else ident(code),
                       "message": None if message == "?" else message,
                       "line": line, "quote": raw})
    return result


def _simple_guard(node, argument):
    if not (isinstance(node, ast.If) and not node.orelse and isinstance(node.test, ast.Attribute)
            and isinstance(node.test.value, ast.Name) and node.test.value.id == argument
            and len(node.body) == 1 and isinstance(node.body[0], ast.Raise)):
        return None
    call = node.body[0].exc
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
            and call.func.id == "Reject" and len(call.args) == 1 and not call.keywords
            and isinstance(call.args[0], ast.Constant) and nonempty(call.args[0].value)):
        return None
    return {"fact": ident(node.test.attr), "code": ident(call.args[0].value),
            "line": node.lineno, "raise_line": node.body[0].lineno}


def guards(text):
    """Carry ordered, unconditional earlier guards across PRD and batch boundaries."""
    try:
        module = ast.parse(text)
    except (SyntaxError, RecursionError, ValueError):
        raise InputError("unparseable synthetic service") from None
    functions = [f for f in module.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    counts = Counter(f.name for f in functions)
    rows = []
    for function in functions:
        args = function.args.posonlyargs + function.args.args
        if not args or isinstance(function, ast.AsyncFunctionDef):
            continue
        known = counts[function.name] == 1 and not function.decorator_list
        prior = []
        for node in function.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue
            guard = _simple_guard(node, args[0].arg)
            if guard is None:
                # A helper, data mutation or unsupported condition can preempt this path.
                known = False
                continue
            rows.append({**guard, "action": ident(function.name),
                         "prior": list(prior) if known else None})
            if len(prior) >= MAX_FACTS:
                known = False
            elif known:
                prior.append(guard["fact"])
    return rows


def messages(text):
    mapping = parse_json(text)
    require(isinstance(mapping, dict) and all(ident(k) and nonempty(v)
                                             for k, v in mapping.items()), "bad message map")
    return mapping


def translations(text):
    mapping = parse_json(text)
    require(isinstance(mapping, dict), "translation table required")
    for code, item in mapping.items():
        ident(code)
        require(isinstance(item, dict) and set(item) == {"public", "source"}
                and nonempty(item["source"]) and ident(item["public"]), "invalid translation entry")
    return mapping


def closure(root, facts):
    """Positive prerequisites in execution order. No command strings are run."""
    visiting, ordered, seen = set(), [], set()

    def visit(key):
        if key in seen:
            return
        require(key not in visiting, f"dependency cycle at {key}")
        require(len(visiting) < MAX_DEPTH, "fact depth budget exceeded")
        require(key in facts, f"unresolved fact {key}")
        node = facts[key]
        require(isinstance(node, dict) and nonempty(node.get("source"))
                and ident(node.get("prepare")), f"invalid fact {key}")
        children = node.get("needs")
        require(isinstance(children, list) and len(children) <= MAX_FACTS
                and all(ident(x) for x in children) and len(set(children)) == len(children),
                f"invalid prerequisites for {key}")
        visiting.add(key)
        for child in children:
            visit(child)
        visiting.remove(key)
        seen.add(key)
        require(len(seen) <= MAX_FACTS, "fact count budget exceeded")
        ordered.append(key)

    visit(ident(root))
    return ordered


def prerequisites(rule, facts):
    """Earlier rejection conditions affect selection but are not positive setup steps."""
    needed = set(closure(rule["fact"], facts))
    for guard in rule["guards"]:
        for fact in guard.get("prior") or ():
            if fact in facts:
                needed.update(closure(fact, facts))
                require(len(needed) <= MAX_FACTS, "branch context budget exceeded")
    return needed


def basis(rule, facts, cases):
    keys = prerequisites(rule, facts)
    return digest([FORMAT, rule, {k: facts[k] for k in keys}, cases])


def check_scope(case):
    target = case.get("check", "both")
    require(target in ("api", "ui", "both"), "case.check must be api, ui or both")
    return target


def read_catalog(root, previous=None):
    """Rehash each source, reuse only matching parsed content in a local index."""
    root = Path(root).resolve(strict=True)
    old = previous if previous and previous.get("format") == FORMAT else {}
    cached = old.get("files", {})
    files, total, hits = {}, 0, 0

    def read(name, parser=parse_json):
        nonlocal total, hits
        if name not in files:
            path = (root / name).resolve(strict=True)
            require(path.is_relative_to(root) and path.is_file(), "source outside catalog")
            text = read_text(path, MAX_FILE)
            total += len(text.encode("utf-8"))
            require(total <= MAX_TOTAL, "source budget exceeded")
            sha = digest(text)
            if name in cached and cached[name]["sha"] == sha:
                value = cached[name]["data"]
                hits += 1
            else:
                value = parser(text)
            files[name] = {"sha": sha, "data": value}
        return files[name]["data"]

    catalog = read("catalog.json")
    require(isinstance(catalog, dict) and catalog.get("data_origin") == "synthetic",
            "synthetic catalog required")
    docs = catalog.get("documents")
    require(isinstance(docs, list) and 1 <= len(docs) <= MAX_FILES, "bad document count")
    facts, cases = read("facts.json"), read("cases.json")
    require(isinstance(facts, dict) and isinstance(cases, list), "bad facts or cases")
    by_rule = defaultdict(list)
    case_ids = set()
    for case in cases:
        require(isinstance(case, dict) and ident(case.get("id")) not in case_ids, "duplicate or invalid case")
        check_scope(case)
        case_ids.add(case["id"])
        by_rule[ident(case.get("requirement_id"))].append(case)

    seen, rules, services, issues = set(), {}, {}, []
    used_guards = set()
    for doc in docs:
        require(isinstance(doc, dict), "invalid document")
        name, module, service = (ident(doc.get(k)) for k in ("id", "module", "service"))
        require(name not in seen, "duplicate document")
        seen.add(name)
        md, py, ui = f"prds/{name}.md", f"backend/{service}.py", f"frontend/{service}.json"
        policy = doc.get("code_policy", "direct")
        require(policy in ("direct", "translated"), "unsupported code policy")
        mapping_path = f"backend/{service}.codes.json"
        mapping = None
        if policy == "translated":
            mapping = read(mapping_path, translations) if (root / mapping_path).exists() else {}
        fixture = doc.get("browser_fixture")
        if fixture is not None:
            page = f"frontend/{ident(fixture)}.html"
            read(page, lambda _: None)  # Include the page digest without caching executable text.
        rows = read(md, table)
        if not rows:
            issues.append(f"NO_RULE_TABLE {name}")
        if service not in services:
            grouped = defaultdict(list)
            for guard in read(py, guards) if (root / py).exists() else []:
                grouped[guard["action"], guard["fact"]].append(guard)
            services[service] = grouped, read(ui, messages) if (root / ui).exists() else {}
        grouped, labels = services[service]
        for row in rows:
            key = row["id"]
            require(key not in rules, f"duplicate rule {key}")
            pair = row["action"], row["fact"]
            used_guards.add((service, *pair))
            matches = grouped.get(pair, [])
            rule = {**row, "prd": name, "module": module, "service": service,
                    "sources": {p: files[p]["sha"] for p in (md, py, ui) if p in files},
                    "guards": matches, "ui_message": labels.get(row["code"])}
            if mapping is not None:
                if mapping_path in files:
                    rule["sources"][mapping_path] = files[mapping_path]["sha"]
                rule["translation"] = None
                if len(matches) == 1 and matches[0]["code"] in mapping:
                    code = matches[0]["code"]
                    rule["translation"] = {"internal": code, **mapping[code]}
            if fixture is not None:
                rule["browser_fixture"] = fixture
                rule["sources"][page] = files[page]["sha"]
            rule["code_policy"] = policy
            rules[key] = rule
    for service, (grouped, _) in services.items():
        for action, fact in grouped:
            if (service, action, fact) not in used_guards:
                issues.append(f"UNMAPPED_GUARD {service}/{action}/{fact}")
    for key in sorted(set(by_rule) - set(rules)):
        issues.append(f"UNMAPPED_CASE {key}")
    fingerprints = {k: basis(r, facts, by_rule[k]) for k, r in rules.items()}
    before = old.get("fingerprints", {})
    index = {"format": FORMAT, "files": files, "fingerprints": fingerprints,
             "coverage": {k: {f: rule[f] for f in ("prd", "module", "service")}
                          for k, rule in rules.items()}}
    impact = {"documents": len(seen), "files_read": len(files), "parse_hits": hits,
              "parsed": len(files) - hits, "source_bytes": total, "catalog_issues": issues,
              "added": sorted(fingerprints.keys() - before.keys()),
              "removed": sorted(before.keys() - fingerprints.keys()),
              "changed": sorted(k for k in fingerprints.keys() & before.keys()
                                if before[k] != fingerprints[k])}
    return index, impact, rules, facts, by_rule


def task_for(rules, facts, by_rule, keys, issues, task_id="error-check"):
    selected, needed, cases = [], set(), []
    for key in keys:
        rule = rules[key]
        selected.append(rule)
        needed.update(prerequisites(rule, facts))
        cases.extend(by_rule[key])
    return {"schema_version": "1", "data_origin": "synthetic", "domain": "errorcodes",
            "task_id": task_id, "rules": selected, "facts": {k: facts[k] for k in sorted(needed)},
            "generated_cases": cases, "catalog_issues": issues, "observations": []}
