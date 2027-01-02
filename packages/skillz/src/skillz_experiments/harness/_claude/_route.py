"""One routing probe: which skill does a raw prompt start? The child stops at its first tool use.

The workspace holds the measured skill whole and each sibling skill as a stub with a `name` and a `description`.
Only a `Skill` tool use that names the measured skill is a start. The text of a reply is not evidence.
"""
# pyright: reportImportCycles=false
from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from skillz_experiments._budget import BudgetExhausted, CallTimeout
from skillz_experiments._candidate import Candidate, make_workspace
from skillz_experiments._cases import CodedError, mapping
from skillz_experiments._runtime import live
from skillz_experiments.harness._claude._claim import claimed
from skillz_experiments.harness._claude._events import (failure, final_event, is_result, loaded_skills, parse_events,
                                                        user_line)
from skillz_experiments.harness._claude._facts import priced
from skillz_experiments.harness._claude._login import workspace_directory
from skillz_experiments.harness._claude._pairs import tool_pairs

if TYPE_CHECKING:
    from skillz_experiments.harness._claude._transport import ClaudeCode


def route_call(claude: ClaudeCode, prompt: str, candidate: Candidate, stubs: Mapping[str, str]) -> dict[str, object]:
    """Send `prompt` as it is, with `candidate` and `stubs` (name to description) staged. Claim one model call.

    Return `started`, and `tool`: the name of the first tool that the model used, or None.
    """
    claude._check_memory()  # pyright: ignore[reportPrivateUsage]
    builtin = claude.inventory().builtin
    claude.check_name(candidate)
    expected = [candidate.skill, *sorted(stubs)]
    with workspace_directory("skillz-route-") as directory:
        workspace = make_workspace(Path(directory) / "workspace")
        _stage(workspace / ".agents/skills", candidate, stubs)
        command, environment = claude._start(workspace, None, expected, stream=True)  # pyright: ignore[reportPrivateUsage]
        ended, lines, returncode, stderr = _probe(claude, prompt, workspace, command, environment)
    events = priced(claude.receipts, claude.role, parse_events("".join(lines)))  # A child that is stopped at a tool use reports no cost.
    builtin = claude.late.adopt(events, expected, claude.inventory(), claude.declared).builtin
    use = next((use for use, _ in tool_pairs(events)), None)
    final = final_event(events)
    failed = not ended or (use is None and final is not None and final.get("is_error") is True)
    _check_skills(claude, events, expected, builtin, failed)
    if failed:
        reason = (failure(returncode, stderr, events, expected, builtin, allowed=claude.declared.skills)
                  or "missing-final-response")
        raise RuntimeError(f"Claude Code fails: {reason} (exit {returncode}); the invocation counts against the budget")
    tool = None if use is None else cast(str, use.get("name"))
    started = use is not None and tool == "Skill" and mapping(use.get("input")).get("skill") == candidate.skill
    return {"started": started, "tool": tool}


def _stage(root: Path, candidate: Candidate, stubs: Mapping[str, str]) -> None:
    candidate.materialize(root / candidate.skill)
    for name, description in stubs.items():
        (root / name).mkdir()
        # A JSON string is a double-quoted YAML scalar, so no description can add a frontmatter field.
        fields = [f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in
                  (("name", name), ("description", description))]
        _ = (root / name / "SKILL.md").write_text("\n".join(["---", *fields, "---", ""]), encoding="utf-8")


def _ends(line: str) -> bool:
    return is_result(line) or next(tool_pairs(parse_events(line)), None) is not None


def _probe(claude: ClaudeCode, prompt: str, workspace: Path, command: list[str],
           environment: dict[str, str]) -> tuple[bool, list[str], int, str]:
    """Run one turn and kill the child at its first tool use, so a trial costs one model call."""
    with claimed(claude, workspace, claude.role) as ready, claude.budget.timed(claude.role):
        with live(command, cwd=workspace, environment=environment) as child:
            try:
                lines, ended = child.turn(user_line(prompt), claude.budget.call_timeout(len(prompt)), _ends, ready)
            except BudgetExhausted:
                if claude.budget.out_of_time():
                    raise
                raise CallTimeout("the routing call ran past its per-call timeout") from None
            if ended:
                child.kill()
            returncode = child.close()
            return ended, lines, returncode, child.stderr


def _check_skills(claude: ClaudeCode, events: list[dict[str, object]], expected: list[str], builtin: frozenset[str],
                  failed: bool) -> None:
    """Stop when the init event lists another skill, or lacks one of the catalog."""
    loaded = loaded_skills(events, builtin)
    if loaded is None:
        if failed:
            return
        raise CodedError("isolation-failed", "Claude Code isolation fails: the stream has no init event")
    loaded = [name for name in loaded if name in expected or name not in claude.declared.skills]
    if set(loaded) - set(expected):
        raise CodedError("isolation-failed", f"Claude Code isolation fails: skills in init event {loaded}, "
                         + f"expected {expected}; the invocation counts against the budget")
    if not failed and (missing := set(expected) - set(loaded) - builtin):
        raise RuntimeError(f"Claude Code did not load the catalog skill(s) {', '.join(sorted(missing))}; "
                           + "the invocation counts against the budget")
