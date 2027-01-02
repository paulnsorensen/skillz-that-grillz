"""Check case fixtures and bind the reviewed inputs without a harness or access to held-out results."""
from __future__ import annotations

import shlex
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import final

from skillz_experiments._cases import CodedError
from skillz_experiments._contract import LOCATION, Contract
from skillz_experiments._intake import DraftCase, IntakeCase
from skillz_experiments._seed import review_hash, reviewed_graders
from skillz_experiments.proof._case_replay import replay_case, replay_diagnostics
from skillz_experiments.proof._git_forms import git_form_findings


def _config_redirect(line: str) -> bool:
    """Spot a direct shell redirect, not a comment or an example inside a quoted argument."""
    if ".config/" not in line or ">" not in line:
        return False
    words = shlex.shlex(line, punctuation_chars="<>;&|")
    words.wordchars = words.wordchars + "${}"  # Keep an unquoted $HOME or ${HOME} with its path.
    prefixes = ("$HOME/.config/", "${HOME}/.config/", "home/.config/")
    try:
        for op, path in pairwise(words):
            if op in (">", ">>", "&>", "&>>") and (
                    path.startswith("~/.config/") or path.removeprefix('"').startswith(prefixes)):
                return True
        return False
    except ValueError:
        # A quote can span several lines. This advisory cannot establish the destination.
        return False


def _fixture_warnings(case: DraftCase) -> Iterator[dict[str, object]]:
    """Report the first suspect line of each setup script. Never execute a case input."""
    file, pointer = case.origin or ("", "")
    for name, script in case.files.items():
        if not name.endswith((".sh", ".bash")) or not isinstance(script, str):
            continue
        for number, line in enumerate(script.splitlines(), 1):
            if _config_redirect(line):
                yield {"code": "case-fixture-claude-config", "severity": "warning", "file": file,
                       "pointer": pointer + "/files",
                       "message": f"case {case.identifier}: {name}:{number} may write to $HOME/.config, read-only in Claude Code on Linux",
                       "fix": "keep setup writes in the workspace; for a Git identity use git -c user.name=... -c user.email=... commit",
                       "data": {"case_id": case.identifier, "fixture": name, "line": number}}
                break


def _review_finding(error: CodedError) -> dict[str, object]:
    return {"code": error.code, "severity": "error", "file": LOCATION, "pointer": "", "message": str(error),
            "fix": "restore the checked grader or repeat plan --multi-pass"}


@final
@dataclass(frozen=True)
class CaseProofs:
    """Apply the runner's kind selection to suite validation and plan review."""

    contract: Contract | None
    chosen: Sequence[str] | None

    replay = staticmethod(replay_case)
    replay_diagnostics = staticmethod(replay_diagnostics)

    def _selected(self, cases: Sequence[DraftCase]) -> dict[str, str]:
        """Map each scored, non-pending case to the kind that `run` scores it as."""
        if self.contract is None or self.chosen is None:
            return {}
        journeys = self.contract.journey_kinds()
        plain = next((kind for kind in self.chosen if kind not in journeys), None)
        selected: dict[str, str] = {}
        for case in cases:
            kind = case.kind if case.journey is not None and case.kind in self.chosen else plain if case.journey is None else None
            if not case.pending and kind is not None:
                selected[case.identifier] = kind
        return selected

    def review(self, drafted: Sequence[DraftCase], planned: Sequence[IntakeCase] | None,
               preview: dict[str, object] | None, findings: list[dict[str, object]], measurement: dict[str, object]) -> None:
        if self.contract is None:
            return
        try:
            if not planned:
                # Report unsafe grader paths even when there are too few families to split.
                _ = reviewed_graders(self.contract, self._selected(drafted).values())
                return
            digest, _ = review_hash(self.contract, planned, measurement)
        except CodedError as error:
            findings.append(_review_finding(error))
            return
        if preview is None or "development" not in preview:
            return
        commands = {case.identifier for case in planned if case.scored and self.contract.grader(case.kind).argv}
        preview["command_cases"] = len(commands)
        preview["manual_cases"] = sum(case.scored and (case.identifier not in commands or self.contract.judged(case.kind))
                                      for case in planned)
        if any(item["severity"] == "error" for item in findings):
            return
        missing = [flag for key, flag in (("model", "--model"), ("harness", "a harness (--harness or --harness-config)"))
                   if measurement.get(key) is None]
        if missing:
            findings.append({"code": "review-settings-missing", "severity": "warning", "file": "", "pointer": "",
                             "message": "The plan shows sizing only. A review needs the run settings.",
                             "fix": "repeat plan --multi-pass with " + " and ".join(missing)})
            return
        preview["review_hash"] = digest

    def validate(self, cases: Sequence[DraftCase]) -> list[dict[str, object]]:
        selected = self._selected(cases)
        findings = git_form_findings(cases)
        findings.extend(warning for case in cases if case.identifier in selected for warning in _fixture_warnings(case))
        return findings
