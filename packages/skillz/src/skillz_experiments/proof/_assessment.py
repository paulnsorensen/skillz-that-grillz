"""Answer draft questions without a split, budget, harness, or access to held-out results."""
from __future__ import annotations

import shlex
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Literal, cast

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import MET_LEVEL, Case, CodedError, Split, case_criteria, loads_untrusted, mapping, string
from skillz_experiments._contract import LOCATION, Contract
from skillz_experiments._intake import DraftCase, IntakeCase, load_draft
from skillz_experiments._records import DEVELOPMENT, conformance, development_key, read_text, required_progress
from skillz_experiments._seed import review_hash, reviewed_graders
from skillz_experiments.proof._git_forms import git_form_findings
from skillz_experiments.proof._regrade import observation_keys, regrade as score_observation, within_score_bounds

_TargetFingerprint = Callable[[Literal["prose", "prose+cli"]], object]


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


@dataclass(frozen=True)
class _Baseline:
    run_id: str
    cases: dict[str, dict[str, object]]
    changed: str | None
    root: Path
    index: dict[str, object]

    @classmethod
    def load(cls, root: Path, target: Path, contract: Contract, fingerprint: _TargetFingerprint) -> _Baseline:
        # This projection is the only allowed source. Older mixed-split reports are not a fallback.
        data = mapping(loads_untrusted(read_text(root, DEVELOPMENT, 8_000_000)))
        if type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError("unsupported development baseline")
        rows = {name: mapping(value) for name, value in mapping(data.get("cases")).items()}
        for row in rows.values():
            scores = row.get("scores")
            if row.get("split") not in ("train", "validation") or not isinstance(scores, list):
                raise ValueError("expected development scores only")
            pair = cast(list[object], scores)
            if len(pair) != 2 or any(type(v) not in (int, float) or not 0 <= cast(float, v) <= 1 for v in pair):
                raise ValueError("expected two baseline scores in [0, 1]")
        changed = None
        if data.get("contract_hash") != contract.identity:
            changed = "contract-changed"
        elif not _same_target(data, target, contract, fingerprint):
            changed = "skill-or-companion-changed"
        return cls(string(data.get("run_id"), "run_id"), rows, changed, root, data)

    def history(self, case: DraftCase, kind: str, regrade: Path | None = None) -> dict[str, object]:
        row = self.cases[case.identifier]
        split = cast(Split, row["split"])
        draft = Case(case.identifier, case.family, split, case.request, case.files, case.expected,
                     case.source, provider_approved=False, kind=kind, journey=case.journey, regression=case.regression)
        reason = self.changed
        matches = row.get("key") == development_key(draft)
        if not matches:
            reason = "case-changed"
        scores = _previous_journey_scores(row, draft if matches else None) if "journey_scores" in row else None
        observations = observation_keys(row) if "observations" in row else None
        if reason:
            if regrade is not None:
                raise ValueError(f"cannot regrade: {reason}")
            return {"split": split, "status": reason}
        result: dict[str, object] = {"split": split, "status": "recorded", "previous_scores": row["scores"]}
        if draft.journey is not None and scores is not None:
            result["previous_journey_scores"] = scores
        if observations is not None:
            result["observations"] = observations
        if regrade is not None:
            result["regrade"] = score_observation(self.root, self.index, row, draft, regrade)
        return result


def _same_target(data: dict[str, object], target: Path, contract: Contract, fingerprint: _TargetFingerprint) -> bool:
    if "target_hash" not in data:
        return data.get("seed_hash") == Candidate.capture(target, [], contract).identity
    edit = data.get("target_edit")
    if edit not in ("prose", "prose+cli"):
        raise ValueError("invalid baseline target edit mode")
    return string(data["target_hash"], "target_hash") == fingerprint(edit)


def _previous_journey_scores(baseline: dict[str, object], case: Case | None) -> list[dict[str, object]]:
    """Check each trial against its own history, even if the draft rubric changed."""
    pair = baseline["journey_scores"]
    if not isinstance(pair, list) or len(cast(list[object], pair)) != 2:
        raise ValueError("expected two journey score observations")
    criteria = (case_criteria(case.expected, case.identifier)
                if case is not None and case.journey is not None else None)
    names = {check.id for check in criteria if check.must} if criteria is not None else None
    observations = [mapping(item) for item in cast(list[object], pair)]
    for row, score in zip(observations, cast(list[float], baseline["scores"]), strict=True):
        if row.keys() != {"required_levels", "required_progress", "conformance", "strict_score"}:
            raise ValueError("unexpected journey score fields")
        levels = mapping(row["required_levels"])
        if (names is not None and levels.keys() != names) or any(
                level is not None and (type(level) is not int or not 1 <= level <= MET_LEVEL)
                for level in levels.values()):
            raise ValueError("invalid required journey levels")
        if type(row["strict_score"]) not in (int, float) or row["strict_score"] != score:
            raise ValueError("invalid journey strict_score: expected the baseline score for this trial")
        graded = [level for level in levels.values() if type(level) is int]
        progress = row["required_progress"]
        if progress is not None:
            if (type(progress) not in (int, float) or not graded or len(graded) != len(levels)
                    or progress != required_progress(graded)):
                raise ValueError("invalid journey required_progress: expected progress from all required levels")
            if not within_score_bounds(criteria, cast(dict[str, int], levels), score):
                raise ValueError("invalid journey strict_score: inconsistent with required levels")
        if row["conformance"] not in ("pass", "fail", "unknown"):
            raise ValueError("invalid journey conformance")
        # A failed load can lack grades. Even full grades cannot prove that a handoff succeeded.
        if row["conformance"] == "pass" and (progress is None or conformance(graded, {}) != "pass"):
            raise ValueError("invalid journey conformance: a pass requires full marks on all required criteria")
    return observations


def _review_finding(error: CodedError) -> dict[str, object]:
    return {"code": error.code, "severity": "error", "file": LOCATION, "pointer": "", "message": str(error),
            "fix": "restore the checked grader or repeat plan --multi-pass"}


@dataclass(frozen=True)
class CaseProofs:
    """Apply the runner's kind selection to either suite validation or a focused draft check."""

    target: Path
    contract: Contract | None
    chosen: Sequence[str] | None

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
               preview: dict[str, object] | None, findings: list[dict[str, object]]) -> None:
        if self.contract is None:
            return
        try:
            if not planned:
                # Report unsafe grader paths even when there are too few families to split.
                _ = reviewed_graders(self.contract, self._selected(drafted).values())
                return
            digest, _ = review_hash(self.contract, planned)
        except CodedError as error:
            findings.append(_review_finding(error))
            return
        if preview is None or "development" not in preview:
            return
        commands = {case.identifier for case in planned if case.scored and self.contract.grader(case.kind).argv}
        preview["command_cases"] = len(commands)
        preview["manual_cases"] = sum(case.scored and (case.identifier not in commands or self.contract.judged(case.kind))
                                      for case in planned)
        if not any(item["severity"] == "error" for item in findings):
            preview["review_hash"] = digest

    def validate(self, cases: Sequence[DraftCase]) -> list[dict[str, object]]:
        selected = self._selected(cases)
        findings = git_form_findings(cases)
        findings.extend(warning for case in cases if case.identifier in selected for warning in _fixture_warnings(case))
        return findings

    def test(self, draft: Path, case_id: str | None, baseline: Path | None,
             regrade: Path | None = None, *, fingerprint: _TargetFingerprint,
             warnings: Sequence[dict[str, object]] = ()) -> dict[str, object]:
        """Explicit authoring names one case. With a baseline, use its fixed development membership."""
        if regrade is not None and (case_id is None or baseline is None):
            raise ValueError("--regrade requires --case and --baseline")
        if case_id is None and baseline is None:
            raise ValueError("name one development --case or supply a --baseline directory")
        if self.contract is None or self.chosen is None:
            raise ValueError("test requires a valid contract and scored kinds")
        prior = _Baseline.load(baseline, self.target, self.contract, fingerprint) if baseline is not None else None
        journeys = self.contract.journey_kinds()
        findings = list(warnings)
        cases = load_draft(draft, journeys, any(kind not in journeys for kind in self.chosen), findings=findings)
        selected = self._selected(cases)
        visible = [c for c in cases if c.identifier in selected and (case_id is None or c.identifier == case_id)
                   and (prior is None or c.identifier in prior.cases)]
        if not visible:
            raise ValueError("no selected development case; check --case, --kind and --baseline")
        rows: dict[str, dict[str, object]] = {}
        histories = ({case.identifier: prior.history(case, selected[case.identifier], regrade) for case in visible}
                     if prior else {})
        counts: Counter[str] = Counter()
        for case in visible:
            name = case.identifier
            kind = selected[name]
            findings.extend(_fixture_warnings(case))
            findings.extend(git_form_findings([case]))
            counts[kind] += 1
            history = histories.get(name, {"status": "not-recorded"})
            rows[name] = {"kind": kind, "baseline": history,
                          "behavior": "not-tested", "requires_judge": self.contract.judged(kind)}
        ok = not any(p["severity"] == "error" for p in findings)
        return {"ok": ok, "scope": "development", "live_calls": 0, "baseline_run": prior.run_id if prior else None,
                "cases": rows, "by_kind": {kind: {"cases": count} for kind, count in counts.items()}, "findings": findings}
