"""Render an eval set as one self-contained HTML page for the person who approves it.

The page has no script and loads nothing. Case text can come from anywhere, so every value is escaped.
"""
from __future__ import annotations

import json
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from html import escape
from typing import Literal, cast

from skillz_experiments._checks import Check, parse_checks
from skillz_experiments._contract import JUDGED
from skillz_experiments._intake import PENDING_KINDS
from skillz_experiments._seed import seed_family
from skillz_experiments.run._design import Choice, Design
from skillz_experiments.run._review_style import STYLE

Case = Mapping[str, object]
State = Literal["new", "approved", "changed", "run"]
PREVIEW = 110
_CODE = re.compile(r"`([^`\n]+)`")
_STATES: dict[State, tuple[str, str]] = {
    "new": ("Not approved yet", "Read the choices and each family. Then answer once in the chat, for the whole set."),
    "run": ("Not approved yet", "Read the choices and each family. Then answer once in the chat, for the whole set. "
            + "The agent also shows the cost of the run there."),
    "changed": ("Changed since the last approval", "The old approval no longer counts. Read the set again, and answer once in the chat."),
    "approved": ("Approved", "You approved this exact set. If a case changes, its hash changes and this approval no longer counts.")}
_BINDS = "The hash covers the cases, their files, how each kind is graded, the wrong answers, and the choices."
_RUN_BINDS = ("The hash covers the cases, their files, their split, the promotion thresholds, the wrong answers, and the choices. "
              + "The contract has its own approval.")


@dataclass(frozen=True)
class Page:
    """The input of the page. `kinds` holds the contract entry of each kind, and `gates` holds each gate path and docstring."""

    skill: str
    cases: Sequence[Case]
    kinds: Mapping[str, Mapping[str, object]]
    gates: Mapping[str, tuple[str, str]]
    design: Design
    case_hash: str
    state: State
    shown: dict[str, str] = field(default_factory=dict[str, str])
    """The family that shows the rules of each gate, by gate path. `_code` fills it, so the page prints those rules once."""


def families(cases: Iterable[Case]) -> dict[str, list[Case]]:
    """Group the cases by family, in file order. A trigger or near-miss case is in no group, because no run scores it."""
    found: dict[str, list[Case]] = {}
    for case in cases:
        if case["kind"] not in PENDING_KINDS:
            found.setdefault(seed_family(case) or str(case["id"]), []).append(case)
    return found


def _scored(case: Case) -> bool:
    """Return False only for a draft case that its run leaves out."""
    return case.get("scored") is not False


def _text(value: object) -> str:
    """Escape `value`, then show each span in backquotes as code."""
    return _CODE.sub(r"<code>\1</code>", escape(str(value)))


def _p(value: object, name: str = "") -> str:
    return f'<p class="{name}">{_text(value)}</p>' if name else f"<p>{_text(value)}</p>"


def _bullets(items: Iterable[str]) -> str:
    """Return a list of items that are HTML already."""
    return "<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def _list(items: Iterable[object]) -> str:
    return _bullets(_text(item) for item in items)


def _fold(summary: str, body: str) -> str:
    return f"<details><summary>{_text(summary)}</summary>{body}</details>"


def _count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _preview(value: object) -> str:
    flat = " ".join(str(value).split())
    return flat if len(flat) <= PREVIEW else flat[:PREVIEW - 1] + "…"


def _field(case: Case, name: str) -> list[object]:
    """Return a list of `expected`, or an empty list when the case has none."""
    expected = case.get("expected")
    value = cast(dict[str, object], expected).get(name) if isinstance(expected, dict) else None
    return cast(list[object], value) if isinstance(value, list) else []


def _good(case: Case) -> str:
    expected = case.get("expected")
    known = cast(dict[str, object], expected) if isinstance(expected, dict) else {}
    output, must, stop = known.get("expected_output"), _field(case, "must"), known.get("final_stop")
    parts = [_p(output)] if output else []
    if must:
        parts += [_p("The agent:") if case.get("brief") else "", _list(must)]
    if stop:
        parts.append(_p(f"The conversation ends at: {stop}."))
    if parts or expected is None or _field(case, "must_not"):
        return "".join(parts) or _p("The case names no good answer.", "gap")
    return f"<pre>{escape(json.dumps(expected, indent=2, ensure_ascii=False))}</pre>"


def _wrong_line(answer: str | None) -> str:
    return _p(answer) if answer else _p("No plausible wrong answer is written for this family.", "gap")


def _wrong(case: Case, answer: str | None) -> str:
    parts = [_wrong_line(answer)]
    if refused := _field(case, "must_not"):
        parts += [_p("These also count against the agent. It:"), _list(refused)]
    return "".join(parts)


def _check_line(check: Check) -> str:
    """Return the HTML of one declared check: its name, its kind, and each option as code."""
    shown: list[str] = []
    for name, value in check.options.items():
        parts = cast(list[object], value) if isinstance(value, list) else [value]
        shown.append(f"{name} " + ", ".join(f"<code>{escape(part if isinstance(part, str) else json.dumps(part))}</code>" for part in parts))
    return f"{escape(check.name)} ({check.kind}: {'; '.join(shown)})"


def _code(page: Page, case: Case, family: str) -> str:
    """Show the rules that code decides. The first case that uses a gate shows its rules, and the others link to that family."""
    kind = str(case["kind"])
    entry = page.kinds.get(kind)
    if entry is None:
        return _p(f"`evals/autoimprove.json` names no grader for the kind `{kind}`, so nothing can score this case yet.", "gap")
    parts: list[str] = []
    if entry["grader"] == "exact-json":
        parts.append(_p("The answer must equal the expected JSON."))
    elif entry["grader"] == "audit":
        parts.append(_p("The built-in audit grader compares the report with the expected findings."))
    if kind in page.gates:
        path, rules = page.gates[kind]
        if first := page.shown.get(path):
            parts.append(f'<p>{_text(f"`{path}`, with the rules shown under")} <a href="#{_anchor(page, first)}">{escape(first)}</a>.</p>')
        else:
            page.shown[path] = family
            parts.append(_p(f"`{path}` runs on each finished case and scores a broken rule 0."))
            parts.append(f'<pre class="rules">{escape(rules)}</pre>' if rules else _p("The file has no text that explains its rules.", "gap"))
    elif argv := cast(list[str], entry.get("argv") or []):
        parts.append(_p(f"The command `{_preview(shlex.join(argv))}` runs on each finished case."))
    checks = [check for source in (entry, case) for check in parse_checks(source.get("checks") or [])]
    if checks:
        parts += [_p("One broken check scores the case 0:"), _bullets(_check_line(check) for check in checks)]
    return "".join(parts) or _p("Nothing. The judge model decides alone.")


def _judge(page: Page, case: Case) -> str:
    """Show the criteria that decide the case first. Name the ones that only repeat the good or the wrong answer by their count."""
    entry = page.kinds.get(str(case["kind"]))
    if entry is not None and entry["grader"] not in JUDGED:
        return _p("Nothing. Code decides this case alone.")
    criteria = [cast(dict[str, object], item) for item in _field(case, "criteria")]
    if not criteria:
        items = _field(case, "assertions")
        return _p("The criteria come later, from these points:") + _list(items) if items else _p("The case has no criteria yet.", "gap")
    vital = [item["text"] for item in criteria if item.get("must")]
    graded = [item for item in criteria if not item.get("must")]
    repeated = [item for item in graded if str(item.get("from", "")).startswith(("must", "expected_output"))]
    other = [item["text"] for item in graded if item not in repeated]
    parts = [_p("The case scores 0 when the judge finds one of these unmet:"), _list(vital)] if vital else []
    if other:
        parts += [_p(f"The judge {'also ' if vital else ''}grades from 1 to 4:"), _list(other)]
    if repeated:
        also = "also " if vital or other else ""
        parts.append(_p(f"The judge {also}grades the points above from 1 to 4 ({_count(len(repeated), 'criterion', 'criteria')})."))
        parts.append(_fold("All criteria, as the judge reads them", _list(item["text"] for item in criteria)))
    return "".join(parts)


def _request(case: Case) -> str:
    parts = [f'<p class="request">{_text(case["request"])}</p>']
    if brief := case.get("brief"):
        parts.append(_fold(f"What the simulated user knows and answers (up to {case.get('max_turns', 8)} agent turns)", _p(brief)))
    if files := cast(Mapping[str, object], case.get("files") or {}):
        parts.append(_fold(f"{_count(len(files), 'file')} at the start", _list(f"`{name}`" for name in files)))
    return "".join(parts)


def _rows(rows: Iterable[tuple[str, str]]) -> str:
    return "<dl>" + "".join(f"<div><dt>{name}</dt><dd>{body}</dd></div>" for name, body in rows) + "</dl>"


def _graded(page: Page, case: Case, family: str) -> list[tuple[str, str]]:
    """Return the rows that say what decides the case. A run does not grade a case of a kind that it leaves out."""
    if not _scored(case):
        return [("Checks", _p("This run does not score this case, so nothing checks it.", "gap"))]
    return [("Code checks", _code(page, case, family)), ("Judge checks", _judge(page, case))]


def _same(first: Case, case: Case) -> bool:
    return all(first.get(name) == case.get(name) for name in ("kind", "expected", "checks", "scored"))


def _other(page: Page, first: Case, case: Case, family: str) -> str:
    """Fold one more case of the family. Show only the parts that differ from the example."""
    body = _request(case)
    if _same(first, case):
        body += _p("It has the same good answer and the same checks as the example.")
    else:
        rows = [("Good answer", _good(case))]
        rows += [("Counts against it", _list(refused))] if (refused := _field(case, "must_not")) else []
        body += _rows([*rows, *_graded(page, case, family)])
    return _fold(f"{case['id']}: {_preview(case['request'])}", body)


def _anchor(page: Page, family: str) -> str:
    return f"family-{list(families(page.cases)).index(family) + 1}"


def _family(page: Page, name: str, cases: Sequence[Case]) -> str:
    first, *rest = cases
    title = f'<h2>{escape(name)} <span class="count">{_count(len(cases), "case")}</span></h2>'
    rows = _rows([("Request", _request(first)), ("Good answer", _good(first)),
                  ("Wrong answer to catch", _wrong(first, page.design.wrong_answers.get(name))), *_graded(page, first, name)])
    notes = [f"Split: `{first['split']}`."] if "split" in first else []
    notes += [f"The example below is `{first['id']}`."] if rest else []
    example = _p(" ".join(notes), "meta") if notes else ""
    more = (f'<div class="more"><h3>{_count(len(rest), "more case")}</h3>'
            + "".join(_other(page, first, case, name) for case in rest) + "</div>") if rest else ""
    return f'<section id="{_anchor(page, name)}">{title}{example}{rows}{more}</section>'


def _choices(title: str, choices: Sequence[Choice], empty: str) -> str:
    items = "".join(f"<li><strong>{_text(item.question)}</strong><span>{_text(item.pick)}</span>"
                    + f'<span class="meta">Reason: {_text(item.reason)}</span></li>' for item in choices)
    return f"<h3>{title}</h3>" + (f'<ul class="choices">{items}</ul>' if items else _p(empty, "meta"))


def _pending(cases: Iterable[Case]) -> str:
    wanted = {kind: [case["request"] for case in cases if case["kind"] == kind] for kind in PENDING_KINDS}
    parts = [f"<h3>{title}</h3>{_list(wanted[kind])}" for kind, title in
             (("trigger", "The skill must start"), ("near-miss", "The skill must stay out")) if wanted[kind]]
    note = _p("These requests check when the skill starts. No run scores them yet.", "meta")
    return f'<section id="starts"><h2>When the skill starts</h2>{note}{"".join(parts)}</section>' if parts else ""


def render(page: Page) -> str:
    groups = families(page.cases)
    pending = len(page.cases) - sum(map(len, groups.values()))
    state, action = _STATES[page.state]
    size = f"{_count(len(page.cases) - pending, 'case')} in {_count(len(groups), 'family', 'families')}"
    size += f", {left_out} not scored in this run" if (left_out := sum(not _scored(case) for case in page.cases)) else ""
    size += f", and {_count(pending, 'start check')}" if pending else ""
    links = "".join(f'<li><a href="#family-{index}">{escape(name)}</a> <span class="count">{_count(len(cases), "case")}</span>'
                    + _wrong_line(page.design.wrong_answers.get(name)) + "</li>" for index, (name, cases) in enumerate(groups.items(), 1))
    rubrics = "".join(_fold(f"The kind `{kind}`", _p(entry["rubric"])) for kind, entry in page.kinds.items()
                      if entry.get("rubric") and any(case["kind"] == kind for case in page.cases))
    by = {who: [choice for choice in page.design.choices if choice.by == who] for who in ("user", "agent")}
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Eval set for {escape(page.skill)}</title>
<style>{STYLE}</style>
</head>
<body>
<header class="{page.state}">
<p class="state">{state}</p>
<h1>Eval set for {escape(page.skill)}</h1>
<p>{size}. {action}</p>
<p class="hash">Hash of this set: <code>{escape(page.case_hash)}</code></p>
<p class="meta">{_RUN_BINDS if page.state == "run" else _BINDS}</p>
</header>
<main>
<section id="choices"><h2>Choices behind the cases</h2>
{_choices("You chose", by["user"], "The agent recorded no choice of yours.")}
{_choices("The agent chose", by["agent"], "The agent recorded no choice of its own.")}
</section>
<nav aria-label="Families"><h2>What each family must catch</h2><ol>{links}</ol></nav>
{"".join(_family(page, name, cases) for name, cases in groups.items())}
{_pending(page.cases)}
{f"<section><h2>General instructions to the judge</h2>{rubrics}</section>" if rubrics else ""}
</main>
</body>
</html>
"""
