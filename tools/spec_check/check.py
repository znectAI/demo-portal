"""spec_check: the specs are valid, traced to tests, and match the code.

    python -m tools.spec_check [--root .] [--strict]

Vendored into each spec-driven project repo from the znectAI platform repo (tools/spec_check);
no agent may change it there. Exit status 1 if there are errors.

What it checks (see the spec-driven delivery design, section 3):
  validity       canonical.yaml is valid JSON Schema 2020-12 and its $refs resolve;
                 persistence.yaml maps to fields that exist, and every non-derived field of a
                 stored entity is stored (or listed under not_stored); use cases have the
                 template's sections, unique criterion IDs, and cite patterns, invariants and
                 NFRs that exist; consumer examples are well formed with unique IDs.
  traceability   every ID a test cites exists; every criterion a plan promises
                 (docs/plans/*.md "Criteria:") has a test; the examples of each mapping
                 module that exists are run by a test.
  conformance    each canonical model class in app.canonical matches canonical.yaml: the same
                 fields, the same required fields, the same enum values.

Work that isn't planned yet is not an error: untested criteria nobody has promised, and
canonical types with no class yet, are warnings. --strict turns them into errors (use it to
check a finished system).

--change is for a change request on a project with code, before its code is written (B9): what
the tests and code have not caught up with yet (tests citing retired items, examples no test runs,
the model classes) is printed as TODO and does not fail; errors in the specs themselves still do.

A project's specs arrive in stages (requirements, then use cases, then the design), and each
stage is checked as far as it goes:
  requirements   specs/requirements/requirements.md: item ids (**R-XXX-n**) are well formed and
                 unique. With nothing else yet, that is all there is to check.
  use cases      the use-case checks above; until the design exists (architecture/overview.md
                 or model/canonical.yaml), the model and persistence aren't required yet.
                 With requirements: every use case names the requirements it covers
                 ("Requirements: R-USE-1, ..."), every id cited exists, and specs/coverage.md
                 accounts for every requirement (see check_coverage).
  design         everything.
  delivery plan  specs/plan.yaml (once the design exists): milestones and stories; every live
                 criterion delivered by exactly one story; every NFR row, invariant, mapping
                 example, consumer and entity built by at least one; dependencies acyclic and
                 never on a later milestone; story sizes within --max-story-lines.
"""

from __future__ import annotations

import argparse
import ast
import importlib
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

SPEC_ID = re.compile(r"\b(?:UC-\d{3}\.AC\d+|NFR-\d+|EX-[A-Z]+-\d+|INV-\d+)\b")
REQ_DEF = re.compile(r"\*\*(R-[A-Z]+-\d+)\*\*")
REQ_LIKE = re.compile(r"\*\*(R-[A-Za-z]+-[^*\s]*)\*\*")  # an attempt at an id, e.g. **R-use-9**
STORY_ID = re.compile(r"\b[A-Z][A-Z0-9]*\.AC\d+\b")  # e.g. BOOT.AC2: story-level, not in specs
# A decision or pattern a test verifies (a foundation story has no use-case criteria to cite)
DECISION_ID = re.compile(r"(?:P-ADR-\d{3}|ADR-\d{3}|[PX]\d+)")
# A rule of a pattern (standards v4): X4.daily, or the project's own X4.local.outbox
ITEM_ID = re.compile(r"\b[PX]\d+\.(?:local\.)?[a-z][a-z0-9-]*")
AC_DEF = re.compile(r"\*\*(UC-\d{3}\.AC\d+)\*\*")
# A criterion dropped or replaced keeps its id, retired: "- **UC-005.AC1** Removed — superseded by C-2"
AC_RETIRED = re.compile(r"\*\*(UC-\d{3}\.AC\d+)\*\*\s*(?:Removed|Superseded)\b", re.IGNORECASE)
# One way to read the space between arguments, so an unclosed call can't take exponential time
# (SonarQube python:S5852, 2026-12-14).
REQ_CALL = re.compile(r"""req\(\s*((?:["'][^"']+["']\s*(?:,\s*)?)+)\)""")
TS_TITLE_ID = re.compile(
    r"\[((?:UC-\d{3}\.AC\d+)|(?:EX-[A-Z]+-\d+)|(?:[PX]\d+\.(?:local\.)?[a-z][a-z0-9-]*))\]")
YAML_BLOCK = re.compile(r"```yaml\n(.*?)```", re.DOTALL)
USE_CASE_SECTIONS = [
    "Goal",
    "Actors",
    "Trigger",
    "Preconditions",
    "Main flow",
    "Alternative and error flows",
    "Data",
    "Rules",
    "Acceptance criteria",
    "Non-functional",
]


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)
    change: bool = False  # change mode: the code and tests lag the specs until the change is built

    def error(self, msg: str) -> None:
        self.errors.append(msg)

    def lag(self, msg: str) -> None:
        """The tests or code differ from the specs: an error, or in change mode work to do."""
        (self.todo if self.change else self.errors).append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


# ---------------------------------------------------------------- loading


def load_yaml(path: Path, report: Report) -> Any:
    try:
        return yaml.safe_load(path.read_text())
    except FileNotFoundError:
        report.error(f"{path}: missing")
    except yaml.YAMLError as exc:
        report.error(f"{path}: not valid YAML ({exc})")
    return None


def rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


# ---------------------------------------------------------------- canonical model


class Canonical:
    def __init__(self, data: dict):
        self.data = data
        self.defs: dict[str, dict] = data.get("$defs") or {}

    def resolve(self, schema: dict) -> tuple[str | None, dict]:
        """Follow a $ref: (def name or None, schema)."""
        ref = schema.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            name = ref.removeprefix("#/$defs/")
            return name, self.defs.get(name, {})
        return None, schema

    def field_schema(self, def_name: str, path: str) -> dict | None:
        """The schema of a dotted field path inside a def, or None if it doesn't exist."""
        schema = self.defs.get(def_name)
        for part in path.split("."):
            if schema is None:
                return None
            _, schema = self.resolve(schema)
            schema = (schema.get("properties") or {}).get(part)
        return schema

    def collection_item(self, spec: str) -> str | None:
        """'Order.lines' -> the def name of the items of Order.lines."""
        owner, _, prop = spec.partition(".")
        schema = self.field_schema(owner, prop)
        if not schema or schema.get("type") != "array":
            return None
        name, _ = self.resolve(schema.get("items") or {})
        return name

    def leaves(self, def_name: str) -> tuple[list[str], list[str], list[str]]:
        """(stored leaf paths, derived paths, collection paths) of a def's fields."""
        stored, derived, collections = [], [], []

        def walk(schema: dict, prefix: str) -> None:
            for name, prop in (schema.get("properties") or {}).items():
                path = f"{prefix}{name}"
                if prop.get("x-derived"):
                    derived.append(path)
                    continue
                if prop.get("type") == "array":
                    collections.append(path)
                    continue
                ref_name, target = self.resolve(prop)
                if ref_name and target.get("type") == "object":
                    walk(target, path + ".")
                else:
                    stored.append(path)

        walk(self.defs.get(def_name, {}), "")
        return stored, derived, collections


def check_canonical(root: Path, report: Report) -> Canonical | None:
    path = root / "specs/architecture/model/canonical.yaml"
    data = load_yaml(path, report)
    if not isinstance(data, dict):
        return None
    try:
        from jsonschema import Draft202012Validator
        from jsonschema.exceptions import SchemaError

        try:
            Draft202012Validator.check_schema(data)
        except SchemaError as exc:
            report.error(f"canonical.yaml is not valid JSON Schema 2020-12: {exc.message}")
    except ImportError:
        report.error(
            "the jsonschema package is needed to validate canonical.yaml "
            "(add it to requirements-dev.txt)"
        )
    model = Canonical(data)
    if not model.defs:
        report.error("canonical.yaml has no $defs")

    def refs(node: Any) -> Iterable[str]:
        if isinstance(node, dict):
            if isinstance(node.get("$ref"), str):
                yield node["$ref"]
            for value in node.values():
                yield from refs(value)
        elif isinstance(node, list):
            for value in node:
                yield from refs(value)

    for ref in sorted(set(refs(data))):
        if not ref.startswith("#/$defs/") or ref.removeprefix("#/$defs/") not in model.defs:
            report.error(f"canonical.yaml: $ref {ref} does not resolve")
    ids = [inv.get("id") for inv in data.get("x-invariants") or []]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        report.error(f"canonical.yaml: invariant {dup} is defined twice")
    return model


def invariant_ids(model: Canonical | None) -> set[str]:
    return {str(i.get("id")) for i in (model.data.get("x-invariants") or [])} if model else set()


# ---------------------------------------------------------------- persistence


def check_persistence(root: Path, model: Canonical, report: Report) -> None:
    data = load_yaml(root / "specs/architecture/persistence.yaml", report)
    if not isinstance(data, dict):
        return
    tables = data.get("tables") or {}
    not_stored = {str(item.get("field")) for item in data.get("not_stored") or []}
    stored_fields: dict[str, set[str]] = {}  # def name -> stored dotted paths
    child_tables: set[str] = set()  # "Order.lines"

    for table, spec in tables.items():
        if not isinstance(spec, dict) or spec.get("sequence") or spec.get("entity") is None:
            continue
        entity = str(spec["entity"])
        if "." in entity:
            def_name = model.collection_item(entity)
            if def_name is None:
                report.error(
                    f"persistence.yaml: table {table}: {entity} is not a collection "
                    "of a canonical type"
                )
                continue
            child_tables.add(entity)
        else:
            def_name = entity
            if def_name not in model.defs:
                report.error(
                    f"persistence.yaml: table {table}: entity {entity} is not in canonical.yaml"
                )
                continue
        for column, col in (spec.get("columns") or {}).items():
            if "field" in col:
                if model.field_schema(def_name, str(col["field"])) is None:
                    report.error(
                        f"persistence.yaml: {table}.{column} maps to {def_name}."
                        f"{col['field']}, which canonical.yaml doesn't define"
                    )
                stored_fields.setdefault(def_name, set()).add(str(col["field"]))
            elif "parent_key" in col:
                owner, _, key = str(col["parent_key"]).partition(".")
                if model.field_schema(owner, key) is None:
                    report.error(
                        f"persistence.yaml: {table}.{column}: parent key "
                        f"{col['parent_key']} doesn't exist"
                    )

    for spec in tables.values():
        if not isinstance(spec, dict) or spec.get("sequence") or spec.get("entity") is None:
            continue
        entity = str(spec["entity"])
        def_name = model.collection_item(entity) if "." in entity else entity
        if not def_name or def_name not in model.defs:
            continue
        stored, _derived, collections = model.leaves(def_name)
        for path in stored:
            if (
                path not in stored_fields.get(def_name, set())
                and f"{def_name}.{path}" not in not_stored
            ):
                report.error(
                    f"persistence.yaml: {def_name}.{path} is neither stored nor listed "
                    "under not_stored"
                )
        for path in collections:
            if f"{def_name}.{path}" not in child_tables and f"{def_name}.{path}" not in not_stored:
                report.error(
                    f"persistence.yaml: collection {def_name}.{path} has no table and "
                    "isn't listed under not_stored"
                )
    for item in not_stored:
        owner, _, path = item.partition(".")
        if model.field_schema(owner, path) is None:
            report.error(
                f"persistence.yaml: not_stored lists {item}, which canonical.yaml doesn't define"
            )


# ---------------------------------------------------------------- use cases


def check_use_cases(
    root: Path, known_refs: set[str], patterns: set[str], report: Report
) -> dict[str, list[str]]:
    """Returns {use case id: [criterion ids]}."""
    criteria: dict[str, list[str]] = {}
    for path in sorted((root / "specs/use-cases").glob("UC-*.md")):
        name = rel(path, root)
        m = re.match(r"(UC-\d{3})-", path.name)
        if not m:
            report.error(f"{name}: file names are UC-nnn-<name>.md")
            continue
        uc = m.group(1)
        text = path.read_text()
        first = text.splitlines()[0] if text else ""
        if not first.startswith(f"# {uc} "):
            report.error(f"{name}: the first line must be '# {uc} <Name>'")
        headings = re.findall(r"^## (.+)$", text, re.MULTILINE)
        for section in USE_CASE_SECTIONS:
            if not any(h.strip().startswith(section) for h in headings):
                report.error(f"{name}: missing section '## {section}'")
        ids = AC_DEF.findall(text)
        if not ids:
            report.error(f"{name}: no acceptance criteria (**{uc}.AC1** ...)")
        for dup in sorted({i for i in ids if ids.count(i) > 1}):
            report.error(f"{name}: criterion {dup} is defined twice")
        for wrong in sorted({i for i in ids if not i.startswith(uc + ".")}):
            report.error(f"{name}: criterion {wrong} doesn't belong to {uc}")
        retired = set(AC_RETIRED.findall(text))
        criteria[uc] = [i for i in ids if i not in retired]  # retired ids are never reused, nor tested
        if ids and not criteria[uc]:
            report.error(f"{name}: every criterion is retired; a use case needs at least one")
        for p in sorted(set(re.findall(r"\bP\d+\b", text))):
            if p not in patterns:
                report.error(f"{name}: cites pattern {p}, which patterns.md doesn't define")
        for ref in sorted(set(re.findall(r"\b(?:INV|NFR)-\d+\b", text))):
            if ref not in known_refs:
                report.error(f"{name}: cites {ref}, which isn't defined")
    if not criteria:
        report.error("specs/use-cases/ has no use cases")
    all_ids = [i for ids in criteria.values() for i in ids]
    for dup in sorted({i for i in all_ids if all_ids.count(i) > 1}):
        report.error(f"criterion {dup} is defined in more than one use case")
    return criteria


def pattern_ids(root: Path) -> set[str]:
    path = root / "specs/architecture/patterns.md"
    return set(re.findall(r"^## (P\d+)\b", path.read_text(), re.MULTILINE)) if path.exists() else set()


def nfr_ids(root: Path) -> set[str]:
    path = root / "specs/architecture/overview.md"
    return (
        set(re.findall(r"^\|\s*(NFR-\d+)\s*\|", path.read_text(), re.MULTILINE)) if path.exists() else set()
    )


# ---------------------------------------------------------------- consumers


def check_consumers(root: Path, report: Report) -> dict[str, list[str]]:
    """Returns {consumer spec stem: [example ids]}."""
    examples: dict[str, list[str]] = {}
    seen: list[str] = []
    for path in sorted((root / "specs/architecture/consumers").glob("*.md")):
        if path.name == "README.md":
            continue
        ids = []
        for block in YAML_BLOCK.findall(path.read_text()):
            try:
                data = yaml.safe_load(block)
            except yaml.YAMLError as exc:
                report.error(f"{rel(path, root)}: an example block is not valid YAML ({exc})")
                continue
            if not isinstance(data, dict) or "id" not in data:
                continue
            missing = [k for k in ("mapping", "input", "output") if k not in data]
            if missing:
                report.error(f"{rel(path, root)}: example {data['id']} has no {', '.join(missing)}")
            if not re.fullmatch(r"EX-[A-Z]+-\d+", str(data["id"])):
                report.error(
                    f"{rel(path, root)}: example id {data['id']} should look like EX-WEB-1"
                )
            ids.append(str(data["id"]))
        seen += ids
        examples[path.stem] = ids
    for dup in sorted({i for i in seen if seen.count(i) > 1}):
        report.error(f"example {dup} is defined more than once")
    return examples


# ---------------------------------------------------------------- traceability


def marker_ids(text: str) -> set[str]:
    """The ids in a Python test file's req(...) calls. Read from the syntax tree, so sample code held
    in a string (a test of a test tool) is not a citation. A file that doesn't parse is read as text.
    worker/worker.py has the same function; worker/tests/test_roles.py checks they agree."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {i for args in REQ_CALL.findall(text) for i in re.findall(r"""["']([^"']+)["']""", args)}
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", getattr(node.func, "id", "")) == "req":
            ids = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            if len(ids) == len(node.args):      # another function called req takes other things too
                found.update(ids)
    return found


def test_citations(root: Path) -> dict[str, set[str]]:
    """{cited id: {test files}} from pytest req markers and [ID] in Vitest titles."""
    cited: dict[str, set[str]] = {}
    py = [p for p in root.rglob("*.py") if "tests" in p.parts or p.name.startswith("test_")]
    ts = [
        p
        for pattern in ("*.test.ts", "*.test.tsx", "*.spec.ts", "*.spec.tsx")
        for p in root.rglob(pattern)
    ]
    for path in py + ts:
        if any(part in (".venv", "node_modules", ".git") for part in path.parts):
            continue
        if path.is_relative_to(root / "tools"):
            continue
        text = path.read_text(errors="ignore")
        found: set[str] = set()
        if path.suffix == ".py":
            found |= marker_ids(text)
        else:
            found |= set(TS_TITLE_ID.findall(text))
        for cid in found:
            cited.setdefault(cid, set()).add(rel(path, root))
    return cited


def promised_criteria(root: Path) -> dict[str, set[str]]:
    """{criterion id: {plan files}} from the 'Criteria:' line of each plan."""
    promised: dict[str, set[str]] = {}
    for path in sorted((root / "docs/plans").glob("*.md")):
        for line in path.read_text(errors="ignore").splitlines():
            if line.lower().startswith("criteria:"):
                for cid in re.findall(r"UC-\d{3}\.AC\d+", line) + ITEM_ID.findall(line):
                    promised.setdefault(cid, set()).add(rel(path, root))
    return promised


def examples_run_generically(root: Path) -> bool:
    """A test that loads every example from the consumer specs (the recommended way)."""
    for path in (root / "tests").rglob("*.py") if (root / "tests").exists() else []:
        if "architecture/consumers" in path.read_text(errors="ignore"):
            return True
    return False


def retired_criteria(root: Path) -> set[str]:
    out: set[str] = set()
    for path in (root / "specs/use-cases").glob("UC-*.md"):
        out.update(AC_RETIRED.findall(path.read_text()))
    return out


BASELINES = "specs/baselines.md"
BASELINE_TAG = re.compile(r"^(requirements|use-cases|design|plan)-v(\d+)$")


def check_baselines(root: Path, report: Report) -> None:
    """specs/baselines.md (written by the orchestrator): one row per signed-off baseline, at most
    one current per layer, and every clarification a row was built from recorded."""
    path = root / BASELINES
    if not path.exists():
        return
    clar = root / CLARIFICATIONS
    entries = set(re.findall(r"^## (C-\d+)\b", clar.read_text(), re.MULTILINE)) if clar.exists() else set()
    seen: set[str] = set()
    current: dict[str, list[str]] = {}
    for raw in path.read_text().splitlines():
        if not raw.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in raw.strip().strip("|").split("|")]
        m = BASELINE_TAG.match(cells[0]) if cells else None
        if not m:
            continue
        if len(cells) < 6:
            report.error(f"{BASELINES}: {cells[0]} needs six columns")
            continue
        tag, built, status = cells[0], cells[2], cells[5]
        if tag in seen:
            report.error(f"{BASELINES}: {tag} has more than one row")
        seen.add(tag)
        if status == "current":
            current.setdefault(m.group(1), []).append(tag)
        for lo, hi in re.findall(r"\bC-(\d+)\.\.C-(\d+)\b", built):
            for n in range(int(lo), int(hi) + 1):
                if f"C-{n}" not in entries:
                    report.error(f"{BASELINES}: {tag} was built from C-{n}, which {CLARIFICATIONS} "
                                 "doesn't record")
        for c in re.findall(r"(?<!\.)\bC-\d+\b(?!\.\.)", built):
            if c not in entries:
                report.error(f"{BASELINES}: {tag} was built from {c}, which {CLARIFICATIONS} doesn't record")
    for layer, tags in sorted(current.items()):
        if len(tags) > 1:
            report.error(f"{BASELINES}: more than one current {layer} baseline ({', '.join(tags)})")


def decision_ids(root: Path) -> set[str]:
    """The project ADRs, platform decisions and patterns a test may cite."""
    adr_dir = root / "specs" / "architecture" / "decisions"
    found = {m.group(0) for p in adr_dir.rglob("*.md") if (m := re.match(r"(?:P-)?ADR-\d{3}", p.name))}
    try:
        from . import standards
        if (root / standards.SELECTION).exists():
            found |= set(standards.selected_ids(standards.load_selection(root)))
    except Exception:  # an unreadable selection is reported by the standards checks
        pass
    return found


def project_items(root: Path) -> dict[str, dict]:
    if not (root / "specs/architecture/standards.yaml").exists():
        return {}
    from tools.spec_check import standards  # imports this module

    return standards.pattern_items(root)


def check_traceability(
    root: Path,
    criteria: dict[str, list[str]],
    examples: dict[str, list[str]],
    known: set[str],
    strict: bool,
    report: Report,
) -> None:
    cited = test_citations(root)
    retired = retired_criteria(root)
    items = project_items(root)
    for cid, files in sorted(cited.items()):
        if SPEC_ID.fullmatch(cid):
            if cid in retired:
                report.lag(f"{', '.join(sorted(files))} cites {cid}, a retired criterion (removed or "
                             "superseded): delete the test or point it at the criterion that replaced it")
            elif cid not in known:
                report.error(f"{', '.join(sorted(files))} cites {cid}, which no spec defines")
        elif items and ITEM_ID.fullmatch(cid):
            item = items.get(cid)
            if item is None:
                report.error(f"{', '.join(sorted(files))} cites {cid}, which no selected pattern has")
            elif item["status"] in ("waived", "not-applicable"):
                report.error(f"{', '.join(sorted(files))} cites {cid}, which this project marks "
                             f"{item['status']}")
        elif STORY_ID.fullmatch(cid):
            report.notes.append(f"{cid} is a story-level criterion (not in specs)")
        elif DECISION_ID.fullmatch(cid):
            if cid in decision_ids(root):
                report.notes.append(f"{cid} is a decision or pattern verified by "
                                    f"{', '.join(sorted(files))}")
            else:
                report.error(f"{', '.join(sorted(files))} cites {cid}, which is neither a selected "
                             "platform standard nor a project ADR")
        else:
            report.error(f"{', '.join(sorted(files))} cites {cid!r}, which isn't a criterion ID")

    promised = promised_criteria(root)
    for cid, plans in sorted(promised.items()):
        if items and ITEM_ID.fullmatch(cid):
            if cid not in items:
                report.error(f"{', '.join(sorted(plans))} promises {cid}, which no selected pattern has")
            elif items[cid]["verify"] == "test" and cid not in cited:
                report.lag(f"{cid} is promised by {', '.join(sorted(plans))} but no test cites it")
        elif ITEM_ID.fullmatch(cid):
            continue  # a project whose standards have no item ids
        elif cid not in known:
            report.error(f"{', '.join(sorted(plans))} promises {cid}, which no spec defines")
        elif cid not in cited:
            report.lag(f"{cid} is promised by {', '.join(sorted(plans))} but no test cites it")
    for uc, ids in sorted(criteria.items()):
        untested = [i for i in ids if i not in cited and i not in promised]
        tested = len(ids) - len([i for i in ids if i not in cited])
        report.notes.append(f"{uc}: {tested} of {len(ids)} criteria tested")
        if untested:
            msg = f"{uc}: no test yet for {', '.join(untested)}"
            report.error(msg) if strict else report.warn(msg)

    wanted = {i: v for i, v in items.items()
              if v["verify"] == "test" and v["status"] in ("active", "overridden")}
    for pid in sorted({v["pattern"] for v in wanted.values()}):
        mine = [i for i, v in wanted.items() if v["pattern"] == pid]
        untested = [i for i in mine if i not in cited and i not in promised]
        report.notes.append(f"{pid}: {sum(i in cited for i in mine)} of {len(mine)} items tested")
        if untested:
            msg = f"{pid}: no test yet for {', '.join(untested)}"
            report.error(msg) if strict else report.warn(msg)

    generic = examples_run_generically(root)
    for stem, ids in sorted(examples.items()):
        module = root / "app" / "mapping" / f"{stem.replace('-', '_')}.py"
        missing = [] if generic else [i for i in ids if i not in cited]
        if module.exists() and missing:
            report.lag(
                f"{rel(module, root)} exists but no test runs examples {', '.join(missing)}"
            )
        elif not module.exists() and ids:
            msg = f"no mapping module {rel(module, root)} yet for examples {', '.join(ids)}"
            report.error(msg) if strict else report.warn(msg)


# ---------------------------------------------------------------- model conformance


def check_conformance(root: Path, model: Canonical, strict: bool, report: Report) -> None:
    if not (root / "app" / "canonical").exists():
        msg = "app/canonical/ doesn't exist yet: model conformance not checked"
        report.lag(msg) if strict else report.warn(msg)
        return
    sys.path.insert(0, str(root))
    try:
        for name in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
            del sys.modules[name]
        module = importlib.import_module("app.canonical")
    except Exception as exc:  # any import failure is a finding, not a crash
        report.lag(f"cannot import app.canonical: {type(exc).__name__}: {exc}")
        return
    finally:
        sys.path.remove(str(root))

    from pydantic import BaseModel

    for name, schema in sorted(model.defs.items()):
        cls = getattr(module, name, None)
        if cls is None:
            msg = f"canonical type {name} has no class in app.canonical yet"
            report.lag(msg) if strict else report.warn(msg)
            continue
        if "enum" in schema:
            if not (isinstance(cls, type) and issubclass(cls, Enum)):
                report.lag(
                    f"app.canonical.{name} should be an Enum (canonical.yaml lists values)"
                )
                continue
            values = {str(v.value) for v in cls}
            expected = {str(v) for v in schema["enum"]}
            if values != expected:
                report.lag(
                    f"app.canonical.{name} values {sorted(values)} differ from "
                    f"canonical.yaml {sorted(expected)}"
                )
            continue
        if not (isinstance(cls, type) and issubclass(cls, BaseModel)):
            report.lag(f"app.canonical.{name} should be a Pydantic model")
            continue
        props = set((schema.get("properties") or {}).keys())
        fields = {f.alias or key for key, f in cls.model_fields.items()}
        if fields != props:
            missing, extra = sorted(props - fields), sorted(fields - props)
            detail = "; ".join(
                x
                for x in (
                    f"missing {missing}" if missing else "",
                    f"extra {extra}" if extra else "",
                )
                if x
            )
            report.lag(f"app.canonical.{name} fields differ from canonical.yaml: {detail}")
        required = set(schema.get("required") or [])
        model_required = {f.alias or key for key, f in cls.model_fields.items() if f.is_required()}
        if model_required != required:
            report.lag(
                f"app.canonical.{name} required fields {sorted(model_required)} differ "
                f"from canonical.yaml {sorted(required)}"
            )


# ---------------------------------------------------------------- requirements


def check_requirements(root: Path, report: Report) -> set[str]:
    """The signed-off requirements' item ids: well formed and unique. Returns the ids."""
    path = root / "specs/requirements/requirements.md"
    if not path.exists():
        return set()
    text = path.read_text()
    ids = REQ_DEF.findall(text)
    for bad in sorted({i for i in REQ_LIKE.findall(text)} - set(ids)):
        report.error(f"requirements.md: {bad} is not a requirement id (R-XXX-n)")
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        report.error(f"requirements.md: {dup} is defined twice")
    report.notes.append(f"requirements: {len(set(ids))} items")
    return set(ids)


# ---------------------------------------------------------------- coverage

UC_REQS = re.compile(r"^Requirements:\s*(.+)$", re.MULTILINE)
REQ_ID = re.compile(r"\bR-[A-Z]+-\d+\b")
AC_FROM = re.compile(r"(?:←|<-)\s*(R-AC-\d+(?:\s*,\s*R-AC-\d+)*)")
COVERAGE = "specs/coverage.md"
# Where each kind of requirement must end up. Prefixes are the requirement document's sections.
CONTEXT = {"GOAL", "HEAD", "SCOPE", "PEOPLE", "IDEA"}  # background: listed, not traced
IN_USE_CASES = {"ROLE", "USE", "RULE", "AC"}  # must reach a use case
IN_DESIGN = {"DATA", "INT", "SRC", "NFR", "SEC", "CON", "TEST"}  # the design's (gate 2)
NOT_TRACED = ("out of scope", "superseded")  # allowed for any item, with a reason
CLARIFICATIONS = "specs/clarifications.md"  # the client's answers to the architect's questions
CLAR_ENTRY = re.compile(r"^## (C-\d+)\b(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
CLAR_REF = re.compile(r"\bC-\d+\b")
CHANGE_REQUESTS = "specs/change-requests.md"   # approved change requests, written by the orchestrator
CR_REF = re.compile(r"\bCR-\d+\b")


def change_request_ids(root: Path) -> set[str]:
    path = root / CHANGE_REQUESTS
    if not path.exists():
        return set()
    return set(re.findall(r"^\|\s*(CR-\d+)\s*\|", path.read_text(), re.MULTILINE))


def clarification_entries(root: Path, req_ids: set[str], report: Report) -> dict[str, set[str]] | None:
    """specs/clarifications.md, if there is one: {C-n: the requirement ids it clarifies}."""
    path = root / CLARIFICATIONS
    if not path.exists():
        return None
    entries: dict[str, set[str]] = {}
    for m in CLAR_ENTRY.finditer(path.read_text()):
        cid, body = m.group(1), m.group(2)
        line = re.search(r"^- Clarifies:(.*)$", body, re.MULTILINE)
        ids = set(REQ_ID.findall(line.group(1))) if line else set()
        if cid in entries:
            report.error(f"{CLARIFICATIONS}: {cid} appears twice")
        sup = re.search(r"^- Supersedes:(.*)$", body, re.MULTILINE)
        for old in CLAR_REF.findall(sup.group(1)) if sup else []:
            if old not in entries:
                report.error(f"{CLARIFICATIONS}: {cid} supersedes {old}, which isn't an earlier entry")
        for i in sorted(ids - req_ids):
            report.error(f"{CLARIFICATIONS}: {cid} clarifies {i}, which requirements.md doesn't define")
        entries[cid] = ids
    return entries


def assumption_ids(text: str) -> set[str]:
    """Ids listed under the requirements' "## Assumptions": guesses nobody confirmed one by one."""
    _, _, rest = text.partition("\n## Assumptions")
    section = rest.split("\n## ", 1)[0]
    return set(REQ_ID.findall(section))


def check_coverage(root: Path, req_ids: set[str], report: Report) -> None:
    """Use cases against the signed-off requirements.

    Each use case cites its requirements on a line "Requirements: R-USE-1, R-RULE-3" under its
    title, and a criterion refined from a requirement's acceptance criterion ends "← R-AC-4".
    A use case that rests on an assumption (the requirements' Assumptions list) lists it under
    "## Assumptions", so reviewers see the guess where it lands.

    specs/coverage.md has one table row per requirement: | R-USE-1 | UC-001 | note |. "Where" is
    use cases (UC-nnn, comma separated), "design" (the design's, gate 2), "context" (background),
    or "out of scope" / "superseded" with a reason in the note."""
    req_text = (root / "specs/requirements/requirements.md").read_text()
    guesses = assumption_ids(req_text)
    cited: dict[str, set[str]] = {}  # requirement id -> use cases that cite it
    ac_sources: set[str] = set()
    ucs: set[str] = set()
    clarified = clarification_entries(root, req_ids, report)
    registered = change_request_ids(root)
    for path in sorted((root / "specs/use-cases").glob("UC-*.md")):
        m = re.match(r"(UC-\d{3})-", path.name)
        if not m:
            continue  # reported by check_use_cases
        uc, name, text = m.group(1), rel(path, root), path.read_text()
        ucs.add(uc)
        line = UC_REQS.search(text)
        mine = set(REQ_ID.findall(line.group(1))) if line else set()
        if not mine:
            report.error(f"{name}: no 'Requirements: R-...' line naming the requirements it covers")
        for i in sorted(set(REQ_ID.findall(text)) - req_ids):
            report.error(f"{name}: cites {i}, which requirements.md doesn't define")
        for c in sorted(set(CLAR_REF.findall(text)) - set(clarified or {})):
            report.error(f"{name}: cites {c}, which {CLARIFICATIONS} doesn't record")
        for c in sorted(set(CR_REF.findall(text)) - registered):
            report.error(f"{name}: cites {c}, which {CHANGE_REQUESTS} doesn't record")
        for line_text in text.splitlines():
            found = AC_FROM.search(line_text)
            if found:
                if not AC_DEF.search(line_text):
                    report.error(f"{name}: '← {found.group(1)}' is not on an acceptance criterion line")
                ac_sources.update(REQ_ID.findall(found.group(1)))
        for i in sorted(set(REQ_ID.findall(text)) & req_ids):
            cited.setdefault(i, set()).add(uc)
        _, _, after = text.partition("\n## Assumptions")
        flagged = set(REQ_ID.findall(after.split("\n## ", 1)[0])) if after else set()
        for i in sorted((set(REQ_ID.findall(text)) & guesses) - flagged):
            report.error(f"{name}: rests on {i}, an assumption nobody confirmed; "
                         "list it under '## Assumptions'")

    path = root / COVERAGE
    if not path.exists():
        report.error(f"{COVERAGE} is missing: it accounts for every requirement")
        return
    rows: dict[str, tuple[str, str]] = {}
    for raw in path.read_text().splitlines():
        cells = [c.strip() for c in raw.strip().strip("|").split("|")] if raw.lstrip().startswith("|") else []
        if len(cells) < 2 or not re.fullmatch(r"R-[A-Za-z]+-\S*", cells[0]):
            continue
        rid, where, note = cells[0], cells[1], cells[2] if len(cells) > 2 else ""
        if rid not in req_ids:
            report.error(f"{COVERAGE}: {rid} isn't a requirement in requirements.md")
        elif rid in rows:
            report.error(f"{COVERAGE}: {rid} has more than one row")
        else:
            rows[rid] = (where, note)
    for rid in sorted(req_ids - set(rows), key=_req_order):
        report.error(f"{COVERAGE}: {rid} is not accounted for")
    for rid, (where, note) in sorted(rows.items(), key=lambda r: _req_order(r[0])):
        kind = rid.split("-")[1]
        low = where.lower()
        targets = set(re.findall(r"\bUC-\d{3}\b", where))
        if low in NOT_TRACED:
            if not note:
                report.error(f"{COVERAGE}: {rid} is {low}: say why in the note")
            elif low == "superseded":
                check_superseded(rid, note, clarified, report)
            continue
        if targets:
            for uc in sorted(targets - ucs):
                report.error(f"{COVERAGE}: {rid} goes to {uc}, which doesn't exist")
            for uc in sorted((targets & ucs) - cited.get(rid, set())):
                report.error(f"{COVERAGE}: {rid} goes to {uc}, but {uc} doesn't cite it")
            if kind == "AC" and rid not in ac_sources:
                report.error(f"{COVERAGE}: {rid} is an acceptance criterion: a criterion must end '← {rid}'")
            continue
        if low == "context" and kind in CONTEXT:
            continue
        if kind in IN_DESIGN and (low == "design" or DESIGN_TARGET.search(where)):
            continue  # the design items it names are checked by check_design_trace
        need = (
            "a use case (UC-nnn)" if kind in IN_USE_CASES
            else "'design'" if kind in IN_DESIGN
            else "'context'" if kind in CONTEXT
            else "a use case, 'design' or 'context'"
        )
        report.error(f"{COVERAGE}: {rid} goes to {where or '(nothing)'}; it needs {need}, or "
                     "'out of scope' / 'superseded' with a reason")
    traced = sum(1 for r in rows if re.search(r"\bUC-\d{3}\b", rows[r][0]))
    report.notes.append(f"coverage: {len(rows)} of {len(req_ids)} requirements accounted for, "
                        f"{traced} traced to use cases")


def check_superseded(rid: str, note: str, clarified: dict[str, set[str]] | None, report: Report) -> None:
    """A signed-off requirement is superseded only by a recorded answer (C-n) that clarifies it."""
    refs = CLAR_REF.findall(note)
    if not refs:
        if clarified is None:
            report.warn(f"{COVERAGE}: {rid} is superseded, but no clarification (C-n) records why")
        else:
            report.error(f"{COVERAGE}: {rid} is superseded: name the clarification (C-n) that "
                         f"replaces it, from {CLARIFICATIONS}")
        return
    for c in refs:
        if clarified is None or c not in clarified:
            report.error(f"{COVERAGE}: {rid} is superseded by {c}, which {CLARIFICATIONS} doesn't record")
        elif rid not in clarified[c]:
            report.error(f"{COVERAGE}: {rid} is superseded by {c}, but {c} doesn't list {rid} under "
                         "'Clarifies'")
    # A later answer about the same requirement replaces the earlier one: cite the newest, or a
    # row could point at the very clarification a change request reversed.
    about = [c for c, ids in (clarified or {}).items() if rid in ids]
    newest = max(about, key=lambda c: int(c.split("-")[1]), default=None)
    if newest and refs and newest not in refs and all(c in (clarified or {}) for c in refs):
        report.error(f"{COVERAGE}: {rid} is superseded by {', '.join(refs)}, but {newest} is the newest "
                     f"answer about {rid}: cite {newest}")


# ---------------------------------------------------------------- design traceability (A4)

ARCH = "specs/architecture"
TESTING = "specs/testing.md"
ADR_FILE = re.compile(r"(ADR-\d{3})-.+\.md$")
DESIGN_TARGET = re.compile(
    r"\b(?:NFR-\d+|INV-\d+|ADR-\d{3}|EX-[A-Z]+-\d+)\b"
    r"|\b(?:consumers|model|persistence)/[\w.-]+|\btesting\.md\b"
)
RETIRED_MARK = re.compile(r"\b(?:Removed|Superseded)\b", re.IGNORECASE)
UC_REF = re.compile(r"\bUC-\d{3}\b(?!\.AC)")
AC_REF = re.compile(r"\bUC-\d{3}\.AC\d+\b")
# Which design items each kind of requirement may land on.
DESIGN_KINDS: dict[str, tuple[str, ...]] = {
    "INT": ("consumers/",),
    "NFR": ("NFR-",),
    "SEC": ("NFR-", "ADR-", "consumers/"),
    "CON": ("NFR-", "ADR-"),
    "DATA": ("model/", "persistence/", "INV-"),
    "SRC": ("model/", "persistence/", "consumers/"),
    "TEST": ("testing.md", "NFR-"),
}


@dataclass
class DesignItem:
    id: str
    where: str
    text: str  # the text the item's citations are read from
    retired: bool = False


def _line(text: str, label: str) -> str:
    m = re.search(rf"^{label}:\s*(.*)$", text, re.MULTILINE)
    return m.group(1) if m else ""


def design_items(root: Path, model: Canonical | None, report: Report) -> dict[str, DesignItem]:
    """Every design item a requirement can land on, keyed by the id coverage.md names it by."""
    items: dict[str, DesignItem] = {}

    def add(item: DesignItem) -> None:
        if item.id in items:
            report.error(f"{item.where}: {item.id} is defined more than once")
        items[item.id] = item

    overview = root / ARCH / "overview.md"
    for raw in overview.read_text().splitlines() if overview.exists() else []:
        m = re.match(r"^\|\s*(NFR-\d+)\s*\|", raw)
        if m:
            add(DesignItem(m.group(1), "overview.md", raw, bool(RETIRED_MARK.search(raw))))
    if model:
        for inv in model.data.get("x-invariants") or []:
            iid = str(inv.get("id"))
            add(DesignItem(iid, "canonical.yaml", yaml.safe_dump(inv), bool(inv.get("retired"))))
        for name, schema in model.defs.items():
            if isinstance(schema, dict) and (schema.get("x-requirements") or schema.get("x-use-cases")):
                cites = (schema.get("x-requirements") or []) + (schema.get("x-use-cases") or [])
                text = " ".join(map(str, cites))
                add(DesignItem(f"model/{name}", "canonical.yaml", text))
    persistence = root / ARCH / "persistence.yaml"
    try:
        data = yaml.safe_load(persistence.read_text()) if persistence.exists() else {}
        tables = (data or {}).get("tables") or {} if isinstance(data, dict) or data is None else {}
    except yaml.YAMLError:
        tables = {}  # reported by check_persistence
    for table, spec in tables.items() if isinstance(tables, dict) else []:
        if isinstance(spec, dict) and spec.get("requirements"):
            cites = " ".join(map(str, spec["requirements"]))
            add(DesignItem(f"persistence/{table}", "persistence.yaml", cites))
    for path in sorted((root / ARCH / "consumers").glob("*.md")):
        if path.name == "README.md":
            continue
        text = path.read_text()
        retired = bool(RETIRED_MARK.search(_line(text, "Status")))
        add(DesignItem(f"consumers/{path.stem}", rel(path, root), text, retired))
        for block in YAML_BLOCK.findall(text):
            try:
                data = yaml.safe_load(block)
            except yaml.YAMLError:
                continue
            if isinstance(data, dict) and "id" in data:
                add(DesignItem(str(data["id"]), rel(path, root), text, retired or bool(data.get("retired"))))
    for path in sorted((root / ARCH / "decisions").glob("ADR-*.md")):
        m = ADR_FILE.match(path.name)
        if not m:
            report.error(f"{rel(path, root)}: project ADR files are ADR-nnn-<name>.md")
            continue
        text = path.read_text()
        first = text.splitlines()[0] if text else ""
        if not first.startswith(f"# {m.group(1)} "):
            report.error(f"{rel(path, root)}: the first line must be '# {m.group(1)} <Title>'")
        add(DesignItem(m.group(1), rel(path, root), text, bool(RETIRED_MARK.search(_line(text, "Status")))))
    testing = root / TESTING
    if testing.exists():
        add(DesignItem("testing.md", TESTING, testing.read_text()))
    return items


def check_design_trace(
    root: Path, req_ids: set[str], model: Canonical | None, live_criteria: set[str], report: Report
) -> None:
    """The design against the requirements and use cases (once both exist).

    Design items name their sources: consumer specs and ADRs on lines "Requirements: R-INT-1"
    and "Use cases: UC-001"; NFR rows in the row itself; invariants with `requirements: [...]`;
    entities with `x-requirements: [...]` (and `x-use-cases`); persistence tables with
    `requirements: [...]`; specs/testing.md anywhere in its text. specs/coverage.md's row for a
    design requirement names the items it went to (`NFR-2, ADR-001`, `consumers/google-calendar`,
    `model/Appointment`, `persistence/bookings`, `testing.md`), and each of them cites it."""
    if not (root / ARCH / "overview.md").exists():
        report.error(f"{ARCH}/overview.md is missing: the design starts there "
                     "(layers, components, NFR table)")
    items = design_items(root, model, report)
    live_ucs = {p.name[:6] for p in (root / "specs/use-cases").glob("UC-*.md")}
    platform = {m.group(1) for p in (root / ARCH / "decisions/platform").glob("P-ADR-*.md")
                if (m := re.match(r"(P-ADR-\d{3})", p.name))}

    for item in items.values():
        if item.retired:
            continue
        for rid in sorted(set(REQ_ID.findall(item.text)) - req_ids):
            report.error(f"{item.where}: {item.id} cites {rid}, which requirements.md doesn't define")
        for uc in sorted(set(UC_REF.findall(item.text)) - live_ucs):
            report.error(f"{item.where}: {item.id} cites {uc}, which isn't a use case")
        for ac in sorted(set(AC_REF.findall(item.text)) - live_criteria):
            report.error(f"{item.where}: {item.id} cites {ac}, which isn't a live criterion")
        if item.id.startswith("NFR-"):
            cells = [c for c in item.text.strip().strip("|").split("|")[1:]]
            plain = re.sub(r"\b[A-Z]+(?:-[A-Z]+)?-\d+(?:\.AC\d+)?\b", "", " ".join(cells))
            if not re.search(r"\d", plain):
                report.error(f"overview.md: {item.id} has no number: a non-functional target is measurable")
        if item.id.startswith("consumers/") and re.search(r"\bR-INT-\d+\b", _line(item.text, "Requirements")):
            heads = [h.strip().lower() for h in re.findall(r"^## (.+)$", item.text, re.MULTILINE)]
            for need in ("auth", "failure"):
                if not any(h.startswith(need) for h in heads):
                    report.error(f"{item.where}: an integration needs a '## {need.capitalize()}' section")
        if item.id.startswith("ADR-"):
            for p in re.findall(r"P-ADR-\d{3}", _line(item.text, "Amends")):
                if p not in platform:
                    report.error(f"{item.where}: amends {p}, which the project doesn't follow "
                                 f"({ARCH}/decisions/platform/ has no copy)")

    # Assumptions nobody confirmed one by one, where the design rests on them: listed in the
    # overview, so the technical reviewer sees them first at gate 2.
    guesses = assumption_ids((root / "specs/requirements/requirements.md").read_text())
    rests_on = {rid for i in items.values() if not i.retired for rid in REQ_ID.findall(i.text)} & guesses
    overview = root / ARCH / "overview.md"
    flagged = assumption_ids(overview.read_text()) if overview.exists() else set()
    for rid in sorted(rests_on - flagged, key=_req_order):
        report.error(f"{ARCH}/overview.md: the design rests on {rid}, an assumption nobody confirmed; "
                     "list it under '## Assumptions'")

    path = root / COVERAGE
    if not path.exists():
        return  # reported by check_coverage
    for raw in path.read_text().splitlines():
        cells = [c.strip() for c in raw.strip().strip("|").split("|")] if raw.lstrip().startswith("|") else []
        if len(cells) < 2 or cells[0] not in req_ids:
            continue
        rid, where = cells[0], cells[1]
        kind = rid.split("-")[1]
        if kind not in IN_DESIGN or where.lower() in NOT_TRACED or UC_REF.search(where):
            continue
        targets = DESIGN_TARGET.findall(where)
        allowed = DESIGN_KINDS.get(kind, ())
        if not targets:
            report.error(f"{COVERAGE}: {rid} goes to {where or '(nothing)'}; now that the design exists, "
                         f"name the design items it went to ({', '.join(a.rstrip('-/') for a in allowed)})")
            continue
        for t in targets:
            item = items.get(t)
            if item is None:
                report.error(f"{COVERAGE}: {rid} goes to {t}, which the design doesn't define")
            elif item.retired:
                report.error(f"{COVERAGE}: {rid} goes to {t}, which is retired")
            elif rid not in REQ_ID.findall(item.text):
                report.error(f"{COVERAGE}: {rid} goes to {t}, but {t} doesn't cite it")
        if not any(t.startswith(allowed) for t in targets if t in items):
            report.error(f"{COVERAGE}: {rid} needs a design item of the right kind "
                         f"({', '.join(a.rstrip('-/') for a in allowed)})")
    live = sum(1 for i in items.values() if not i.retired)
    report.notes.append(f"design: {live} items traced")


def retired_design_ids(root: Path, model: Canonical | None) -> set[str]:
    return {i.id for i in design_items(root, model, Report()).values() if i.retired}


def _req_order(rid: str) -> tuple[str, int]:
    kind, _, n = rid[2:].rpartition("-")
    return kind, int(n) if n.isdigit() else 0


# ---------------------------------------------------------------- screens and observability (A4b)

SCREENS = "specs/architecture/screens.md"
SCREEN_ROW = re.compile(r"^\|\s*\*\*([A-Z]\d+)\b[^*|]*\*\*\s*\|(.*)$")
EX_REF = re.compile(r"\bEX-[A-Z]+-\d+\b")


def follows(root: Path, padr: str) -> bool:
    """The project follows a platform decision when it holds a copy of it (standards/README.md)."""
    return any((root / ARCH / "decisions/platform").glob(f"{padr}-*.md"))


def _sections(text: str) -> dict[str, str]:
    """{heading (lower case): body} for each '## ' section."""
    out: dict[str, str] = {}
    for m in re.finditer(r"^## (.+?)\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL):
        out[m.group(1).strip().lower()] = m.group(2)
    return out


def _section(text: str, name: str) -> str | None:
    """The body of the first '## ' section whose heading starts with `name` (lower case)."""
    return next((body for head, body in _sections(text).items() if head.startswith(name)), None)


def check_screens(
    root: Path, examples: dict[str, list[str]], live_criteria: set[str], retired: set[str],
    report: Report,
) -> None:
    """specs/architecture/screens.md (P-ADR-008): every screen of the web UI, the criteria it
    serves and the web consumer's examples that fix what it shows; navigation; wireframes.

    Required when the project follows P-ADR-008 and has a web consumer (examples EX-WEB-n).
    Every screen names live criteria and existing examples, appears in the navigation diagram and
    has a wireframe; every example of a web consumer is on at least one screen, so the plan, which
    builds every example, builds every screen state."""
    path = root / SCREENS
    defined = {i for ids in examples.values() for i in ids}
    web = {stem for stem, ids in examples.items() if any(i.startswith("EX-WEB-") for i in ids)}
    if not path.exists():
        if web and follows(root, "P-ADR-008"):
            report.error(f"{SCREENS} is missing: P-ADR-008 needs the screens of the web UI "
                         f"({', '.join(f'consumers/{s}' for s in sorted(web))})")
        return
    text = path.read_text()
    table = _section(text, "screens")
    nav = _section(text, "navigation")
    frames = _section(text, "wireframes")
    for name, body in (("Screens", table), ("Navigation", nav), ("Wireframes", frames)):
        if body is None:
            report.error(f"{SCREENS}: no '## {name}' section")
    screens: dict[str, tuple[set[str], set[str]]] = {}
    for line in (table or "").splitlines():
        m = SCREEN_ROW.match(line.strip())
        if not m:
            continue
        sid, rest = m.group(1), m.group(2)
        if sid in screens:
            report.error(f"{SCREENS}: screen {sid} is listed twice")
        cells = [c.strip() for c in rest.strip().strip("|").split("|")]
        serves = cells[2] if len(cells) > 2 else ""
        views = cells[3] if len(cells) > 3 else ""
        screens[sid] = (set(AC_REF.findall(serves)), set(EX_REF.findall(views)))
    if table is not None and not screens:
        report.error(f"{SCREENS}: the Screens table lists no screens (rows start '| **P1 Name** |')")
    shown: set[str] = set()
    for sid, (acs, exs) in sorted(screens.items()):
        for ac in sorted(acs):
            if ac not in live_criteria:
                report.error(f"{SCREENS}: {sid} serves {ac}, which isn't a live criterion")
        if not exs:
            report.error(f"{SCREENS}: {sid} names no view-model example (EX-WEB-n) for what it shows")
        for ex in sorted(exs):
            if ex in retired:
                report.error(f"{SCREENS}: {sid} shows {ex}, which is retired")
            elif ex not in defined:
                report.error(f"{SCREENS}: {sid} shows {ex}, which no consumer spec defines")
        shown |= exs
        if nav is not None and not re.search(rf"\b{sid}\b", nav):
            report.error(f"{SCREENS}: {sid} isn't in the navigation diagram")
        if frames is not None and not re.search(rf"\*\*{sid}\b", frames):
            report.error(f"{SCREENS}: {sid} has no wireframe (a block headed **{sid} ...**)")
    if nav is not None and "```mermaid" not in nav:
        report.error(f"{SCREENS}: the navigation is a Mermaid flowchart (```mermaid)")
    web |= {stem for stem, ids in examples.items() if set(ids) & shown}
    for stem in sorted(web):
        missing = [i for i in examples[stem] if i not in shown and i not in retired]
        if missing:
            report.error(f"{SCREENS}: no screen shows {', '.join(missing)} (consumers/{stem}); "
                         "every web view model belongs to a screen state")
    report.notes.append(f"screens: {len(screens)} screens, {len(shown)} view models")


def check_observability(root: Path, report: Report) -> None:
    """The overview's '## Observability' section (P-ADR-007): how the trace id crosses each of the
    project's interfaces, naming every consumer spec."""
    overview = root / ARCH / "overview.md"
    if not follows(root, "P-ADR-007") or not overview.exists():
        return
    body = _section(overview.read_text(), "observability")
    if body is None:
        report.error(f"{ARCH}/overview.md: no '## Observability' section (P-ADR-007: how the trace id "
                     "crosses each interface, the log fields, the error reference, the alerts)")
        return
    if "trace" not in body.lower():
        report.error(f"{ARCH}/overview.md: the Observability section doesn't say how the trace id travels")
    rows = re.findall(r"^\|\s*NFR-\d+\s*\|.*$", overview.read_text(), re.MULTILINE)
    if not any("trace" in r.lower() and not RETIRED_MARK.search(r) for r in rows):
        report.error(f"{ARCH}/overview.md: no NFR row for tracing (P-ADR-007): the plan builds every NFR "
                     "row, so the trace id, log lines and error references need one")
    for path in sorted((root / ARCH / "consumers").glob("*.md")):
        if path.name == "README.md":
            continue
        if path.stem not in body:
            report.error(f"{ARCH}/overview.md: the Observability section doesn't say how the trace "
                         f"crosses consumers/{path.stem}")


# ---------------------------------------------------------------- delivery plan (A5)

PLAN = "specs/plan.yaml"
STORY_KEY = re.compile(r"^S-\d{3}$")
MILESTONE_KEY = re.compile(r"^M\d+$")
FOUNDATION = "foundation"
DEFAULT_STORY_LINES = 500  # the build pipeline's default max_diff_lines: a story's PR can't be larger
# Design items every one of which some story must build (the rest, ADRs, tables and testing.md,
# may be named but needn't be).
MUST_BUILD = ("NFR-", "INV-", "EX-", "consumers/", "model/")


def check_plan(
    root: Path, criteria: dict[str, list[str]], model: Canonical | None, report: Report,
    max_story_lines: int = DEFAULT_STORY_LINES,
) -> None:
    """specs/plan.yaml, the delivery plan, against the use cases and the design.

    Milestones in order; stories with frozen ids S-nnn, each under a use case (or "foundation"),
    delivering criteria and building design items, depending on earlier stories. Every live
    criterion is delivered by exactly one live story, and every NFR row, invariant, mapping
    example, consumer and entity is built by at least one."""
    data = load_yaml(root / PLAN, report)
    if not isinstance(data, dict):
        if data is not None:
            report.error(f"{PLAN}: expected a mapping with 'milestones' and 'stories'")
        return
    milestones = data.get("milestones") or []
    stories = data.get("stories") or []
    if not isinstance(milestones, list) or not milestones:
        report.error(f"{PLAN}: no milestones")
        milestones = []
    if not isinstance(stories, list) or not stories:
        report.error(f"{PLAN}: no stories")
        stories = []

    order: dict[str, int] = {}
    for i, m in enumerate(milestones):
        mid = str(m.get("id")) if isinstance(m, dict) else ""
        if not MILESTONE_KEY.match(mid):
            report.error(f"{PLAN}: milestone {mid or i + 1}: ids are M1, M2, ...")
            continue
        if mid in order:
            report.error(f"{PLAN}: milestone {mid} is defined twice")
        if not str(m.get("title") or "").strip() or not str(m.get("goal") or "").strip():
            report.error(f"{PLAN}: milestone {mid} needs a title and a goal")
        order[mid] = i

    live_ucs = set(criteria)
    live_criteria = {c for ids in criteria.values() for c in ids}
    retired_acs = retired_criteria(root)
    items = design_items(root, model, Report())
    by_id: dict[str, dict] = {}
    entries: list[tuple[str, dict]] = []
    for s in stories:
        sid = str(s.get("id")) if isinstance(s, dict) else ""
        if not STORY_KEY.match(sid):
            report.error(f"{PLAN}: story {sid or '?'}: ids are S-001, S-002, ...")
            continue
        if sid in by_id:
            report.error(f"{PLAN}: story {sid} is defined twice (ids are never reused)")
        by_id.setdefault(sid, s)
        entries.append((sid, s))

    def ids(s: dict, key: str) -> list[str]:
        v = s.get(key) or []
        return [str(x) for x in v] if isinstance(v, list) else [str(v)]

    live = {sid: s for sid, s in by_id.items() if not s.get("retired")}
    delivered: dict[str, list[str]] = {}
    built: set[str] = set()
    for sid, s in entries:
        if s.get("retired"):
            if not RETIRED_MARK.search(str(s["retired"])):
                report.error(f"{PLAN}: {sid} retired: say 'Removed' or 'Superseded by S-nnn (CR-n)'")
            if ids(s, "delivers"):
                report.error(f"{PLAN}: {sid} is retired and still delivers criteria")
            continue
        where = f"{PLAN}: {sid}"
        if not str(s.get("title") or "").strip():
            report.error(f"{where} has no title")
        if str(s.get("milestone")) not in order:
            report.error(f"{where} is in milestone {s.get('milestone')}, which the plan doesn't define")
        parent = str(s.get("parent") or "")
        if parent != FOUNDATION and parent not in live_ucs:
            report.error(f"{where}: parent {parent or '(none)'} is neither a use case nor '{FOUNDATION}'")
        for ac in ids(s, "delivers"):
            if ac in retired_acs:
                report.error(f"{where} delivers {ac}, a retired criterion")
            elif ac not in live_criteria:
                report.error(f"{where} delivers {ac}, which no use case defines")
            else:
                delivered.setdefault(ac, []).append(sid)
                if parent != FOUNDATION and not ac.startswith(parent + "."):
                    report.warn(f"{where} delivers {ac} but sits under {parent}")
        for d in ids(s, "design"):
            item = items.get(d)
            if item is None:
                report.error(f"{where} builds {d}, which the design doesn't define")
            elif item.retired:
                report.error(f"{where} builds {d}, which is retired")
            else:
                built.add(d)
        for dep in ids(s, "depends_on"):
            if dep not in by_id:
                report.error(f"{where} depends on {dep}, which the plan doesn't define")
            elif by_id[dep].get("retired"):
                report.error(f"{where} depends on {dep}, which is retired")
            elif order.get(str(by_id[dep].get("milestone")), -1) > order.get(str(s.get("milestone")), -1):
                report.error(f"{where} depends on {dep}, which is in a later milestone")
        size = s.get("size") or {}
        lines = size.get("diff_lines") if isinstance(size, dict) else None
        if not isinstance(lines, int) or lines <= 0:
            report.error(f"{where} needs size: {{files: n, diff_lines: n}}")
        elif lines > max_story_lines:
            report.error(f"{where} is {lines} diff lines; split it (a story is at most {max_story_lines})")
        if not str(s.get("notes") or "").strip():
            report.error(f"{where} has no notes (its scope, and what is left to other stories)")

    # Dependencies form no cycle.
    state: dict[str, int] = {}

    def visit(sid: str, path: list[str]) -> None:
        if state.get(sid) == 2:
            return
        if state.get(sid) == 1:
            report.error(f"{PLAN}: dependency cycle {' -> '.join(path[path.index(sid):] + [sid])}")
            return
        state[sid] = 1
        for dep in ids(live[sid], "depends_on"):
            if dep in live:
                visit(dep, path + [sid])
        state[sid] = 2

    for sid in live:
        visit(sid, [])

    for ac in sorted(live_criteria):
        who = delivered.get(ac, [])
        if not who:
            report.error(f"{PLAN}: no story delivers {ac}")
        elif len(who) > 1:
            report.error(f"{PLAN}: {ac} is delivered by {', '.join(who)}; exactly one story delivers it")
    for d, item in sorted(items.items()):
        if not item.retired and d.startswith(MUST_BUILD) and d not in built:
            report.error(f"{PLAN}: no story builds {d}")
    report.notes.append(f"delivery plan: {len(live)} stories in {len(order)} milestones")


# ---------------------------------------------------------------- main


def run(root: Path, strict: bool = False, max_story_lines: int = DEFAULT_STORY_LINES,
        change: bool = False) -> Report:
    report = Report(change=change)
    if not (root / "specs" / "constitution.md").exists():
        report.error("no specs/constitution.md: not a spec-driven repo")
        return report
    req_ids = check_requirements(root, report)
    check_baselines(root, report)
    arch = root / "specs/architecture"
    has_design = (arch / "overview.md").exists() or (arch / "model/canonical.yaml").exists()
    selecting = (root / "specs/architecture/standards.yaml").exists()
    if selecting:
        from tools.spec_check import standards  # imports this module

        standards.check(root, report, has_design)
    has_use_cases = any((root / "specs/use-cases").glob("UC-*.md"))
    if not has_design and not has_use_cases:
        report.notes.append(
            "no use cases or design yet: the architect hasn't written the specs"
            if (root / "specs/requirements/requirements.md").exists()
            else "no requirements yet: a new project"
        )
        return report
    model = None
    if has_design:
        model = check_canonical(root, report)
    else:
        report.notes.append("no design yet: the model and persistence come with the design")
    if model:
        check_persistence(root, model, report)
    patterns = pattern_ids(root)
    if selecting and not has_design:
        # the design selects the patterns: until then a use case may name any the library offers
        patterns |= standards.library_patterns(root)
    if not patterns:
        report.error("specs/architecture/patterns.md defines no patterns (## P1 ...)")
    criteria = check_use_cases(root, invariant_ids(model) | nfr_ids(root), patterns, report)
    if req_ids and has_use_cases:
        check_coverage(root, req_ids, report)
    examples = check_consumers(root, report)
    known = (
        {i for ids in criteria.values() for i in ids}
        | {i for ids in examples.values() for i in ids}
        | nfr_ids(root)
        | invariant_ids(model)
    )
    if req_ids and has_use_cases and has_design:
        check_design_trace(root, req_ids, model, {i for ids in criteria.values() for i in ids}, report)
    retired = retired_design_ids(root, model) if has_design else set()
    if has_design:
        live = {i for ids in criteria.values() for i in ids} - retired_criteria(root)
        check_screens(root, examples, live, retired, report)
        check_observability(root, report)
    examples = {stem: [i for i in ids if i not in retired] for stem, ids in examples.items()}
    check_traceability(root, criteria, examples, known, strict, report)  # retired: reported below
    for did, files in sorted(test_citations(root).items()):
        if did in retired:
            report.lag(f"{', '.join(sorted(files))} cites {did}, a retired design item: delete the test "
                         "or point it at the item that replaced it")
    if (root / PLAN).exists():
        if req_ids and has_use_cases and has_design:
            check_plan(root, criteria, model, report, max_story_lines)
        else:
            report.error(f"{PLAN}: a delivery plan needs requirements, use cases and the design first")
    if model:
        check_conformance(root, model, strict, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.spec_check", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--root", type=Path, default=Path("."), help="repository root (default: .)")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="unplanned and untested work are errors too (for a finished system)",
    )
    parser.add_argument("--quiet", action="store_true", help="only errors and warnings")
    parser.add_argument("--change", action="store_true",
                        help="a change request before its code: differences between the specs and the "
                             "tests or code are listed as TODO, not errors (spec errors still fail)")
    parser.add_argument("--render-standards", action="store_true",
                        help="write the standards copies from specs/architecture/standards.yaml, then exit")
    parser.add_argument("--max-story-lines", type=int, default=DEFAULT_STORY_LINES,
                        help=f"largest story the delivery plan may size (default {DEFAULT_STORY_LINES})")
    args = parser.parse_args(argv)
    if args.render_standards:
        from tools.spec_check import standards

        try:
            changed = standards.render(args.root.resolve())
        except standards.StandardsError as exc:
            print(f"ERROR  {exc}")
            return 1
        print("\n".join(changed) or "standards: the copies are up to date")
        return 0
    report = run(args.root.resolve(), args.strict, args.max_story_lines, change=args.change)
    for line in report.errors:
        print(f"ERROR  {line}")
    for line in report.todo:
        print(f"TODO   {line}")
    for line in report.warnings:
        print(f"WARN   {line}")
    if not args.quiet:
        for line in report.notes:
            print(f"       {line}")
    print(f"spec_check: {len(report.errors)} errors, {len(report.warnings)} warnings"
          + (f", {len(report.todo)} to do for the change" if args.change else ""))
    return 1 if report.errors else 0
