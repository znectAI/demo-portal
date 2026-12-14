"""The platform standards a project follows: selected from the library, rendered, checked.

The library (znectAI's standards/library.yaml and the files it names) is vendored read-only into
the project as tools/standards/, for the project's stack. The project's selection is
specs/architecture/standards.yaml:

    library: v3
    stack: python-fastapi
    selected:
      - {id: P1, because: mandatory}
      - {id: X2, because: [R-SEC-6, audit_log]}
    rejected:
      - {id: P5, because: no feed or export requirement}

`render(root)` writes, from the selection and the vendored library:
- specs/architecture/decisions/platform/<P-ADR>.md for each selected decision (and removes the
  copies of decisions no longer selected);
- specs/architecture/patterns.md: for each selected pattern, the library's generic text and the
  stack's binding between `<!-- library Xn begin/end -->` markers (never edited in the project),
  followed by the project's own block, `### Xn in this project`, which the render keeps.

`check(root, report, has_design)` (run by the spec checker when standards.yaml exists): the
selection is valid (known ids, the mandatory set, `requires`, a reason for each choice); the
copies are exactly the render; a project block for an unselected pattern, or a deviation that
cites no project ADR, is an error; once there is a design, the library's signals: a design
signal (or a requirement kind) whose entry isn't selected is an error, a keyword in the
requirements or use cases a warning unless the entry is rejected with a reason.

Items (library v4): a pattern's rules have ids, `X4.daily`, rendered as a table in the library
text. A project inherits them all; in the pattern's project block, one bullet each:

    - **Tailor** `X4.daily`: runs at 02:00.
    - **Deviation** `X4.daily` (ADR-004): weekly instead.          (replaces the rule, keeps the id)
    - **Waive** `X4.log-retention` (ADR-005): no application logs are kept.
    - **Applies** `X4.subject-search`, `X4.subject-export`
    - **Not applicable** `X4.erase-refused`: nothing can be in progress.   (conditional items only)
    - **Add** `X4.local.outbox` (test; CR-4): sent rows are deleted after 90 days.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import yaml

LIBRARY_DIR = "tools/standards"
SELECTION = "specs/architecture/standards.yaml"
PATTERNS = "specs/architecture/patterns.md"
PLATFORM = "specs/architecture/decisions/platform"
DECISIONS = "specs/architecture/decisions"
RENDER_CMD = "python -m tools.spec_check --render-standards"
PATTERN_KINDS = ("use-case", "cross-cutting")
SEGMENT = re.compile(r"\n---\n\n<!-- library (\S+) begin -->\n")
DEVIATION = re.compile(r"\*\*Deviation\*\*[^\n]*")
ADR_ID = re.compile(r"\bADR-\d{3}\b")
REF_LIKE = re.compile(r"\b(?:R-[A-Z]+-\d+|UC-\d{3}(?:\.AC\d+)?|NFR-\d+|ADR-\d{3}|C-\d+)\b")
NO_PROJECT_TEXT = "Nothing specific to this project yet."
ITEM_ID = re.compile(r"[PX]\d+\.(?:local\.)?[a-z][a-z0-9-]*")
VERIFY = ("test", "check", "review")
MARKER = re.compile(r"^- \*\*(Tailor|Deviation|Waive|Applies|Not applicable|Add)\*\*\s*(.*)$", re.DOTALL)
NAMED = re.compile(r"`(" + ITEM_ID.pattern + r")`")
SOURCE = re.compile(r"\b(?:R-[A-Z]+-\d+|UC-\d{3}(?:\.AC\d+)?|NFR-\d+|ADR-\d{3}|C-\d+|CR-\d+)\b")


class StandardsError(ValueError):
    pass


def header(version: str, source: str) -> str:
    return (
        f"> Source: znectAI standards {version}, {source}. Do not edit here:\n"
        "> amend it with a project ADR, or change the standard.\n\n"
    )


# ---------------------------------------------------------------- library


def load_library(lib_dir: Path) -> dict:
    path = lib_dir / "library.yaml"
    if not path.exists():
        raise StandardsError(f"no {path}: the standards library isn't vendored")
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise StandardsError(f"{path} has no entries")
    return data


def entries(lib: dict) -> dict[str, dict]:
    return {e["id"]: e for e in lib["entries"]}


def vendor(standards: Path, lib_dir: Path, stack: str) -> list[Path]:
    """Copy the library for one stack (index, every generic file, the stack's bindings) into
    lib_dir, replacing what was there. Returns the files written."""
    lib = load_library(standards)
    if stack not in lib.get("stacks", []):
        raise StandardsError(f"the standards library has no stack {stack!r}")
    if lib_dir.exists():
        shutil.rmtree(lib_dir)
    files = ["library.yaml", "patterns/README.md"]
    for e in lib["entries"]:
        files.append(e["file"])
        binding = (e.get("bindings") or {}).get(stack)
        if binding:
            files.append(binding["file"])
    written = []
    for rel in files:
        dest = lib_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(standards / rel, dest)
        written.append(dest)
    return written


def library_patterns(root: Path) -> set[str]:
    """The use-case pattern ids the vendored library offers (empty if it isn't vendored). Before
    the design selects patterns, a use case may name any of them."""
    try:
        lib = load_library(root / LIBRARY_DIR)
    except StandardsError:
        return set()
    return {e["id"] for e in lib["entries"] if e["kind"] == "use-case"}


# ---------------------------------------------------------------- selection


def load_selection(root: Path) -> dict:
    data = yaml.safe_load((root / SELECTION).read_text())
    if not isinstance(data, dict):
        raise StandardsError(f"{SELECTION} is not a mapping")
    return data


def _items(sel: dict, key: str) -> list[dict]:
    items = sel.get(key) or []
    return [i for i in items if isinstance(i, dict) and "id" in i] if isinstance(items, list) else []


def selected_ids(sel: dict) -> list[str]:
    return [str(i["id"]) for i in _items(sel, "selected")]


def mandatory_selection(lib: dict, stack: str) -> dict:
    """The selection a new project starts with: the mandatory entries."""
    return {
        "library": lib["version"],
        "stack": stack,
        "selected": [{"id": e["id"], "because": "mandatory"} for e in lib["entries"] if e["mandatory"]],
        "rejected": [],
    }


def write_selection(root: Path, sel: dict) -> Path:
    path = root / SELECTION
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        "# The platform standards this project follows (docs: tools/standards/library.yaml).\n"
        "# The architect selects entries at design, with the requirement or design item behind\n"
        f"# each; then `{RENDER_CMD}` writes the copies.\n"
    )
    path.write_text(text + yaml.safe_dump(sel, sort_keys=False, width=100))
    return path


# ---------------------------------------------------------------- render


def _items_table(e: dict) -> str:
    if not e.get("items"):
        return ""
    rows = [f"| `{e['id']}.{i['id']}`{' *' if i.get('when') else ''} | {i['rule']} | {i['verify']} |"
            for i in e["items"]]
    note = ("\n\n\\* conditional: the project block says whether it applies."
            if any(i.get("when") for i in e["items"]) else "")
    return ("\n\n**Items.** Tests cite these ids.\n\n| Id | Rule | Verified by |\n|---|---|---|\n"
            + "\n".join(rows) + note)


def _locked(lib_dir: Path, e: dict, stack: str) -> str:
    binding = (e.get("bindings") or {}).get(stack)
    if binding is None:
        raise StandardsError(f"{e['id']} has no binding for stack {stack!r}")
    maturity = binding.get("maturity", "draft")
    ref = f", reference: {binding['reference']}" if binding.get("reference") else ""
    return (
        (lib_dir / e["file"]).read_text().rstrip()
        + _items_table(e)
        + f"\n\n**Binding ({stack}, {maturity}{ref}).** "
        + (lib_dir / binding["file"]).read_text().rstrip()
        + "\n"
    )


def _prelude(lib_dir: Path, lib: dict, stack: str) -> str:
    return (
        header(lib["version"], f"library.yaml (patterns, {stack})")
        + f"# Pattern catalogue — {stack}\n\n"
        + (lib_dir / "patterns/README.md").read_text().rstrip()
        + "\n\nThe text between `<!-- library … -->` markers comes from the library: never edit it here."
        + "\nEach pattern's `### … in this project` block is this project's own: its values, its"
        + "\nvariations, its reference implementation once built, and any **Deviation** (citing the"
        + "\nproject ADR that decides it). The render keeps those blocks.\n"
    )


def parse_patterns(text: str) -> tuple[str, list[tuple[str, str, str | None]]]:
    """(prelude, [(id, locked text, project block or None if the end marker is missing)])."""
    parts = SEGMENT.split(text)
    out = []
    for i in range(1, len(parts), 2):
        pid, body = parts[i], parts[i + 1]
        end = f"<!-- library {pid} end -->\n"
        if end in body:
            locked, project = body.split(end, 1)
            out.append((pid, locked, project))
        else:
            out.append((pid, body, None))
    return parts[0], out


def default_block(pid: str) -> str:
    return f"\n### {pid} in this project\n\n{NO_PROJECT_TEXT}\n"


def has_project_text(block: str) -> bool:
    body = re.sub(r"^\s*### \S+ in this project\s*", "", block)
    return bool(body.strip()) and body.strip() != NO_PROJECT_TEXT


def render_patterns(lib_dir: Path, lib: dict, stack: str, ids: list[str],
                    existing: str | None = None) -> str:
    """patterns.md for the selected pattern ids, keeping the project blocks of `existing`."""
    known = entries(lib)
    blocks: dict[str, str] = {}
    if existing:
        for pid, _, project in parse_patterns(existing)[1]:
            if project is not None:
                blocks[pid] = project
    chosen = [i for kind in PATTERN_KINDS for i in known if known[i]["kind"] == kind and i in ids]
    lost = sorted(p for p, b in blocks.items() if p not in chosen and has_project_text(b))
    if lost:
        raise StandardsError(
            f"{PATTERNS} has project text for {', '.join(lost)}, which the selection no longer has: "
            "move what still applies, delete the block, then render")
    out = [_prelude(lib_dir, lib, stack)]
    for pid in chosen:
        out.append(f"\n---\n\n<!-- library {pid} begin -->\n{_locked(lib_dir, known[pid], stack)}"
                   f"<!-- library {pid} end -->\n{blocks.get(pid) or default_block(pid)}")
    return "".join(out)


def decision_copies(lib_dir: Path, lib: dict, ids: list[str]) -> dict[str, str]:
    """{file name: text} for the selected decisions."""
    copies = {}
    for e in lib["entries"]:
        if e["kind"] == "decision" and e["id"] in ids:
            text = (lib_dir / e["file"]).read_text()
            copies[Path(e["file"]).name] = header(lib["version"], e["file"]) + text
    return copies


def render(root: Path) -> list[str]:
    """Write the copies the selection calls for. Returns the paths changed (relative to root)."""
    lib_dir = root / LIBRARY_DIR
    lib = load_library(lib_dir)
    sel = load_selection(root)
    stack = str(sel.get("stack") or "")
    ids = selected_ids(sel)
    known = entries(lib)
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise StandardsError(f"{SELECTION} selects {', '.join(unknown)}, which the library doesn't have")
    changed = []

    def put(rel: str, text: str) -> None:
        path = root / rel
        if not path.exists() or path.read_text() != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            changed.append(rel)

    copies = decision_copies(lib_dir, lib, ids)
    for name, text in copies.items():
        put(f"{PLATFORM}/{name}", text)
    for path in sorted((root / PLATFORM).glob("P-ADR-*.md")):
        if path.name not in copies:
            path.unlink()
            changed.append(f"{PLATFORM}/{path.name}")
    patterns = root / PATTERNS
    put(PATTERNS, render_patterns(lib_dir, lib, stack, ids,
                                  patterns.read_text() if patterns.exists() else None))
    return changed


# ---------------------------------------------------------------- items


def _bullets(block: str) -> list[str]:
    """The top-level bullets of a project block, each with its indented continuation lines."""
    out: list[str] = []
    open_ = False
    for line in block.splitlines():
        if line.startswith("- "):
            out.append(line.rstrip())
            open_ = True
        elif open_ and line.startswith((" ", "\t")) and line.strip():
            out[-1] += " " + line.strip()
        else:
            open_ = False
    return out


def pattern_items(root: Path, report: Any = None, has_design: bool = False) -> dict[str, dict]:
    """The effective items of the selected patterns: {id: {pattern, verify, status, local}}.
    status is active, overridden, waived, not-applicable or unstated (a conditional item the
    project block says nothing about). Empty for a library without items. With a report, the
    block's item bullets are checked."""
    try:
        lib = load_library(root / LIBRARY_DIR)
        ids = selected_ids(load_selection(root))
    except (StandardsError, yaml.YAMLError, OSError):
        return {}
    known = entries(lib)
    out: dict[str, dict] = {}
    for pid in ids:
        for item in (known.get(pid) or {}).get("items") or []:
            out[f"{pid}.{item['id']}"] = {
                "pattern": pid, "verify": item["verify"], "local": False,
                "status": "unstated" if item.get("when") else "active",
                "conditional": bool(item.get("when"))}
    if not out or not (root / PATTERNS).exists():
        return out
    with_items = {v["pattern"] for v in out.values()}
    adrs = {p.name[:7] for p in (root / DECISIONS).glob("ADR-*.md")}
    changes = root / "specs/change-requests.md"
    recorded = set(re.findall(r"\bCR-\d+\b", changes.read_text())) if changes.exists() else set()
    refs = known_references(root) | recorded

    def error(text: str) -> None:
        if report is not None:
            report.error(f"{PATTERNS}: {text}")

    for pid, _, block in parse_patterns((root / PATTERNS).read_text())[1]:
        if pid not in with_items or block is None:
            continue
        for bullet in _bullets(block):
            m = MARKER.match(bullet)
            if not m:
                continue
            kind, rest = m.group(1), m.group(2)
            head = rest.split(":", 1)[0]
            named = NAMED.findall(head)
            if not named:
                error(f"a **{kind}** in {pid} names no item id (`{pid}.<name>`)")
                continue
            if kind == "Add":
                new = named[0]
                if not new.startswith(f"{pid}.local."):
                    error(f"an added item in {pid} is named `{pid}.local.<name>`, not `{new}`")
                    continue
                if new in out:
                    error(f"`{new}` is added twice")
                    continue
                verify = next((v for v in VERIFY if re.search(rf"\(\s*{v}\b", head)), None)
                if verify is None:
                    error(f"`{new}` doesn't say how it is verified: (test|check|review; source)")
                sources = set(SOURCE.findall(head))
                if not sources:
                    error(f"`{new}` names no requirement, use case, ADR or CR it implements")
                for bad in sorted(sources - refs):
                    error(f"`{new}` cites {bad}, which doesn't exist")
                out[new] = {"pattern": pid, "verify": verify or "test", "local": True,
                            "status": "active", "conditional": False}
                continue
            cited = set(ADR_ID.findall(head.replace("P-ADR-", "")))
            if kind in ("Deviation", "Waive"):
                if not cited:
                    error(f"a **{kind}** of {', '.join(named)} cites no project ADR")
                for bad in sorted(cited - adrs):
                    error(f"a **{kind}** of {', '.join(named)} cites {bad}, which doesn't exist")
            for name in named:
                item = out.get(name)
                if item is None or item["pattern"] != pid:
                    error(f"{pid} has no item `{name}`")
                elif kind == "Waive":
                    item["status"] = "waived"
                elif kind == "Deviation":
                    item["status"] = "overridden"
                elif kind == "Applies":
                    item["status"] = "active"
                elif kind == "Not applicable":
                    if not item["conditional"]:
                        error(f"`{name}` isn't conditional: waive it, citing a project ADR")
                    elif ":" not in rest or not rest.split(":", 1)[1].strip():
                        error(f"**Not applicable** `{name}` gives no reason")
                    else:
                        item["status"] = "not-applicable"
    unstated = sorted(i for i, v in out.items() if v["status"] == "unstated")
    if unstated and has_design:
        error(f"say whether these apply (**Applies** or **Not applicable** with a reason): "
              f"{', '.join(unstated)}")
    return out


# ---------------------------------------------------------------- signals


def _text(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def _consumer_section(text: str, word: str) -> str:
    m = re.search(rf"^## [^\n]*{word}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S | re.I)
    return m.group(1) if m else ""


def design_facts(root: Path) -> dict[str, Any]:
    arch = root / "specs/architecture"
    consumers = {p.stem: p.read_text() for p in sorted((arch / "consumers").glob("*.md"))
                 if p.name != "README.md"}
    try:
        persistence = yaml.safe_load(_text(arch / "persistence.yaml")) or {}
    except yaml.YAMLError:
        persistence = {}
    tables = persistence.get("tables") if isinstance(persistence, dict) else None
    tables = tables if isinstance(tables, dict) else {}
    directions = {stem: _consumer_section(t, "Direction").lower() for stem, t in consumers.items()}
    return {
        "consumers": consumers,
        "tables": tables,
        "canonical": _text(arch / "model/canonical.yaml"),
        "overview": _text(arch / "overview.md"),
        "screens": (arch / "screens.md").exists(),
        "directions": directions,
    }


def _design_reasons(signal: dict, f: dict) -> list[str]:
    """Why a `design:` signal fires (empty if it doesn't)."""
    why = []
    for key, want in signal.items():
        if key == "consumer_web":
            web = [s for s, t in f["consumers"].items() if re.search(r"^id:\s*EX-WEB-", t, re.M)]
            why += [f"consumers/{s}.md has web examples" for s in web]
            if f["screens"]:
                why.append("screens.md exists")
        elif key == "consumer_direction":
            why += [f"consumers/{s}.md is {want}" for s, d in f["directions"].items()
                    if re.search(rf"\b{want}\b", d)]
        elif key == "inbound_webhook":
            why += [f"consumers/{s}.md has a webhook" for s, t in f["consumers"].items()
                    if re.search(r"\bwebhook", t, re.I)]
        elif key == "table_named":
            why += [f"persistence table {t}" for t in f["tables"] if t in want]
        elif key == "table_retention":
            why += [f"persistence table {t} has a retention" for t, v in f["tables"].items()
                    if isinstance(v, dict) and v.get("retention")]
        elif key == "entity_field":
            why += [f"the model has a {w} field" for w in want
                    if re.search(rf"^\s+{re.escape(w)}:", f["canonical"], re.M)]
        elif key == "screens" and f["screens"]:
            why.append("screens.md exists")
        elif key == "overview_jobs" and re.search(
                r"\bscheduler\b|\bscheduled jobs?\b|\*\*jobs\b", f["overview"], re.I):
            why.append("overview.md has scheduled jobs")
    return why


def signals(root: Path, lib: dict) -> dict[str, tuple[list[str], list[str]]]:
    """{entry id: (strong reasons, keyword reasons)} for the entries whose signals fire."""
    f = design_facts(root)
    requirements = _text(root / "specs/requirements/requirements.md")
    words = (requirements + "\n" + "\n".join(
        p.read_text() for p in sorted((root / "specs/use-cases").glob("UC-*.md")))).lower()
    fired = {}
    for e in lib["entries"]:
        strong, weak = [], []
        for signal in e.get("applies_when") or []:
            for kind in signal.get("requirement_kind") or []:
                found = sorted(set(re.findall(rf"\*\*(R-{kind}-\d+)\*\*", requirements)))
                if found:
                    strong.append(f"{len(found)} {kind} requirements ({found[0]}, ...)")
            if signal.get("design"):
                strong += _design_reasons(signal["design"], f)
            weak += [f'"{w}" in the requirements or use cases'
                     for w in signal.get("requirement_text") or [] if w.lower() in words]
        if strong or weak:
            fired[e["id"]] = (strong, weak)
    return fired


# ---------------------------------------------------------------- check


def known_references(root: Path) -> set[str]:
    refs = set(re.findall(r"\*\*(R-[A-Z]+-\d+)\*\*", _text(root / "specs/requirements/requirements.md")))
    for uc in (root / "specs/use-cases").glob("UC-*.md"):
        refs.add(uc.name[:6])
        refs |= set(re.findall(r"\*\*(UC-\d{3}\.AC\d+)\*\*", uc.read_text()))
    arch = root / "specs/architecture"
    refs |= set(re.findall(r"^\|\s*(NFR-\d+)\s*\|", _text(arch / "overview.md"), re.M))
    refs |= {p.name[:7] for p in (arch / "decisions").glob("ADR-*.md")}
    refs |= set(re.findall(r"^#+\s*(C-\d+)\b", _text(root / "specs/clarifications.md"), re.M))
    f = design_facts(root)
    refs |= set(f["tables"]) | set(f["consumers"])
    if f["screens"]:
        refs.add("screens.md")
    return refs


def _reasons(item: dict) -> list[str]:
    because = item.get("because")
    if isinstance(because, str):
        return [because] if because.strip() else []
    return [str(b) for b in because if str(b).strip()] if isinstance(because, list) else []


def check(root: Path, report: Any, has_design: bool) -> None:
    lib_dir = root / LIBRARY_DIR
    try:
        lib = load_library(lib_dir)
        sel = load_selection(root)
    except (StandardsError, yaml.YAMLError) as exc:
        report.error(f"{SELECTION}: {exc}")
        return
    known = entries(lib)
    stack = str(sel.get("stack") or "")
    if sel.get("library") != lib["version"]:
        report.error(f"{SELECTION} pins library {sel.get('library')!r} but {LIBRARY_DIR} is "
                     f"{lib['version']!r}: re-vendor the library or change the pin")
    if stack not in lib.get("stacks", []):
        report.error(f"{SELECTION}: stack {stack!r} isn't in the library")
        return
    ids = selected_ids(sel)
    rejected = {str(i["id"]): _reasons(i) for i in _items(sel, "rejected")}
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        report.error(f"{SELECTION} selects {dup} twice")
    for eid in sorted(set(ids) | set(rejected)):
        if eid not in known:
            report.error(f"{SELECTION} names {eid}, which the library doesn't have")
    for eid in sorted(set(ids) & set(rejected)):
        report.error(f"{SELECTION} both selects and rejects {eid}")
    for eid, e in known.items():
        if e["mandatory"] and eid not in ids:
            report.error(f"{SELECTION} doesn't select {eid} ({e['name']}): every project follows it")
    for eid in ids:
        for dep in (known.get(eid) or {}).get("requires") or []:
            if dep not in ids:
                report.error(f"{SELECTION} selects {eid}, which needs {dep}: select {dep} too")
    for eid, reasons in sorted(rejected.items()):
        if not reasons:
            report.error(f"{SELECTION} rejects {eid} without a reason")
    if has_design:
        refs = known_references(root)
        for item in _items(sel, "selected"):
            eid, reasons = str(item["id"]), _reasons(item)
            if eid not in known or known[eid]["mandatory"]:
                continue
            cited = {r for reason in reasons for r in REF_LIKE.findall(reason)}
            for bad in sorted(cited - refs):
                report.error(f"{SELECTION}: {eid} gives {bad} as a reason, which doesn't exist")
            plain = [r for reason in reasons for r in [reason.strip()] if r in refs]
            if not (cited & refs) and not plain:
                report.error(f"{SELECTION}: {eid} has no reason that names a requirement, use case, "
                             "table, consumer or ADR of this project")
        for eid, (strong, weak) in sorted(signals(root, lib).items()):
            if eid in ids or known[eid]["mandatory"]:
                continue
            adr_reason = set(ADR_ID.findall(" ".join(rejected.get(eid, [])).replace("P-ADR-", "")))
            if strong and adr_reason & refs:
                report.notes.append(f"standards: {eid} rejected by {', '.join(sorted(adr_reason & refs))} "
                                    f"although the design shows {strong[0]}")
            elif strong:
                report.error(f"the design calls for {eid} ({known[eid]['name']}): {'; '.join(strong[:3])}. "
                             f"Select it in {SELECTION}, or reject it citing the project ADR that "
                             "decides against it")
            elif not rejected.get(eid):
                report.warn(f"{eid} ({known[eid]['name']}) may apply: {'; '.join(weak[:3])}. Select it, "
                            f"or reject it with a reason in {SELECTION}")
    _check_copies(root, lib_dir, lib, stack, [i for i in ids if i in known], report)
    pattern_items(root, report, has_design)


def _check_copies(root: Path, lib_dir: Path, lib: dict, stack: str, ids: list[str], report: Any) -> None:
    copies = decision_copies(lib_dir, lib, ids)
    for name, text in sorted(copies.items()):
        path = root / PLATFORM / name
        if not path.exists():
            report.error(f"{PLATFORM}/{name} is missing: run `{RENDER_CMD}`")
        elif path.read_text() != text:
            report.error(f"{PLATFORM}/{name} differs from the library: amend it with a project ADR "
                         f"instead, and run `{RENDER_CMD}`")
    for path in sorted((root / PLATFORM).glob("P-ADR-*.md")):
        if path.name not in copies:
            report.error(f"{PLATFORM}/{path.name} isn't selected in {SELECTION}: run `{RENDER_CMD}`")
    path = root / PATTERNS
    if not path.exists():
        report.error(f"{PATTERNS} is missing: run `{RENDER_CMD}`")
        return
    text = path.read_text()
    prelude, parts = parse_patterns(text)
    known = entries(lib)
    if prelude != _prelude(lib_dir, lib, stack):
        report.error(f"{PATTERNS}: the text before the first pattern differs from the library: "
                     f"run `{RENDER_CMD}`")
    present = []
    adrs = {p.name[:7] for p in (root / DECISIONS).glob("ADR-*.md")}
    for pid, locked, project in parts:
        present.append(pid)
        if project is None:
            report.error(f"{PATTERNS}: {pid} has no end marker: run `{RENDER_CMD}`")
            continue
        if pid not in ids:
            if has_project_text(project):
                report.error(f"{PATTERNS} has project text for {pid}, which isn't selected")
            continue
        if pid in known and locked != _locked(lib_dir, known[pid], stack):
            report.error(f"{PATTERNS}: the library text of {pid} was edited: put project changes in "
                         f"`### {pid} in this project`, then run `{RENDER_CMD}`")
        if not project.lstrip("\n").startswith(f"### {pid} in this project"):
            report.error(f"{PATTERNS}: {pid}'s project block should start `### {pid} in this project`")
        for line in DEVIATION.findall(project):
            cited = set(ADR_ID.findall(line.replace("P-ADR-", "")))
            if not cited:
                report.error(f"{PATTERNS}: a deviation in {pid} cites no project ADR: {line[:80]}")
            for bad in sorted(cited - adrs):
                report.error(f"{PATTERNS}: a deviation in {pid} cites {bad}, which doesn't exist")
    wanted = [i for kind in PATTERN_KINDS for i in known if known[i]["kind"] == kind and i in ids]
    missing = [i for i in wanted if i not in present]
    if missing:
        report.error(f"{PATTERNS} lacks {', '.join(missing)}: run `{RENDER_CMD}`")
    elif [p for p in present if p in wanted] != wanted:
        report.error(f"{PATTERNS}: the patterns are out of order: run `{RENDER_CMD}`")
    report.notes.append(f"standards: library {lib['version']}, {len(ids)} entries selected "
                        f"({sum(1 for i in ids if i in known and not known[i]['mandatory'])} beyond the "
                        "mandatory set)")
