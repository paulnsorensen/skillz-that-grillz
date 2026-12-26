"""Answer draft questions without a split, budget, harness, or access to held-out results."""
from __future__ import annotations

import shlex
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Literal, cast, final

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import MET_LEVEL, Case, CodedError, Split, case_criteria, loads_untrusted, mapping, string
from skillz_experiments._contract import Contract
from skillz_experiments._intake import DraftCase, IntakeCase, load_draft
from skillz_experiments._records import (
    DEVELOPMENT, conformance, development_key, grader_fingerprint, proof_problem,
    read_text, required_progress,
)
from skillz_experiments.proof._case_replay import replay_case, replay_diagnostics
from skillz_experiments.proof._fixtures import fixture_files
from skillz_experiments.proof._git_forms import git_form_findings
from skillz_experiments.proof._probe import ProofDigests, fixture_digests, probe_case_proofs, selected_kinds
from skillz_experiments.proof._regrade import observation_keys, regrade as score_observation, within_score_bounds
from skillz_experiments.proof._review import command_fingerprint, needs_human_review, review_digest, review_finding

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
    file, pointer = case.proof_origin or ("", "")
    for name, script in case.files.items():
        if not name.endswith((".sh", ".bash")) or not isinstance(script, str):
            continue
        for number, line in enumerate(script.splitlines(), 1):
            if _config_redirect(line):
                yield {"code": "case-fixture-claude-config", "severity": "warning", "file": file,
                       "pointer": pointer.removesuffix("/proof") + "/files",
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


@final
@dataclass(frozen=True)
class CaseProofs:
    """Apply the runner's kind selection to either suite validation or a focused draft check."""

    target: Path
    contract: Contract | None
    chosen: Sequence[str] | None
    _checked: dict[str, ProofDigests] = field(default_factory=dict, init=False, repr=False, compare=False)
    _checked_graders: list[str | None] = field(default_factory=list, init=False, repr=False, compare=False)
    replay = staticmethod(replay_case)
    replay_diagnostics = staticmethod(replay_diagnostics)
    @staticmethod
    def review_hash(target: Path, contract: Contract, cases: Sequence[IntakeCase]) -> tuple[str, str | None]:
        """Bind the reviewed split, grader and examples. Rechecking the digest never executes a command."""
        controls: dict[str, ProofDigests] = {}
        for case in cases:
            if needs_human_review(contract, case) and case.human_review is None:
                raise CodedError("review-changed", f"case {case.identifier} needs human_review; repeat plan --multi-pass")
            if not case.scored or not contract.grader(case.kind).argv:
                continue
            refs = mapping(case.proof)
            if proof_problem(refs) or set(refs) != {"pass", "fail"}:
                raise ValueError(f"review needs both proof sides for {case.identifier}")
            controls[case.identifier] = {
                side: fixture_digests(fixture_files(target, string(path, side), case.journey is not None))
                for side, path in refs.items()}
        graders = command_fingerprint(contract, cases)
        return review_digest(contract, cases, controls, graders), graders

    def review(self, planned: Sequence[IntakeCase] | None, preview: dict[str, object] | None,
               findings: list[dict[str, object]]) -> None:
        """An executable control must discriminate. Other graders require explicit human review."""
        if self.contract is None or not planned or preview is None or "development" not in preview:
            return
        commands = {case.identifier for case in planned if case.scored and self.contract.grader(case.kind).argv}
        preview["control_cases"] = len(commands)
        manual = [case for case in planned if needs_human_review(self.contract, case)]
        preview["manual_cases"] = len(manual)
        for case in manual:
            if case.human_review is None:
                file, pointer = case.proof_origin or ("", "")
                findings.append({"code": "case-human-review-missing", "severity": "error", "file": file,
                                 "pointer": pointer.removesuffix("/proof") + "/human_review",
                                 "message": f"case {case.identifier} needs human sign-off",
                                 "fix": "Have a human check this case and add a human_review sign-off."})
        for item in findings:
            if item["code"] == "case-proof-missing" and mapping(item["data"])["case_id"] in commands:
                item["severity"] = "error"
        controls = {name: self._checked.get(name, {}) for name in commands}
        if all(sides.keys() == {"pass", "fail"} for sides in controls.values()) and not any(
                item["severity"] == "error" for item in findings):
            try:
                graders = command_fingerprint(self.contract, planned)
                if self._checked_graders != [graders]:
                    raise CodedError("review-changed", "command grader changed during proof checks; repeat plan --multi-pass")
            except CodedError as error:
                findings.append(review_finding(error))
            else:
                preview["review_hash"] = review_digest(self.contract, planned, controls, graders)

    def validate(self, drafted: Sequence[DraftCase] | None, seeded: Sequence[Mapping[str, object]] | None,
                 origins: Mapping[str, tuple[str, str]], draft: bool, *, multi_pass: bool = False) -> list[dict[str, object]]:
        """Check unselected seed metadata, then run the selected draft proofs for validate."""
        self._checked.clear()
        self._checked_graders.clear()
        scored = drafted or []
        graders = self.contract.kinds if self.contract is not None else {}
        selected = selected_kinds(self.contract, self.chosen, scored)
        if multi_pass:
            try:
                self._checked_graders.append(grader_fingerprint({
                    kind: graders[kind].argv for kind in dict.fromkeys(selected.values()) if graders[kind].argv}))
            except CodedError as error:
                return [review_finding(error)]
        known = set[str]() if draft else {case.identifier for case in scored}
        unscored = [DraftCase(str(case["id"]), str(case["id"]), str(case["kind"]), "", "skill", {}, None,
                              proof=case.get("proof", {}), proof_origin=origins.get(str(case["id"])))
                    for case in seeded or [] if str(case["id"]) not in known]
        findings = probe_case_proofs(self.target, unscored, {}, {})
        findings.extend(git_form_findings(scored))
        findings.extend(warning for case in scored if case.identifier in selected for warning in _fixture_warnings(case))
        return findings + probe_case_proofs(self.target, scored, graders, selected, checked=self._checked)

    def test(self, draft: Path, case_id: str | None, baseline: Path | None, execute: bool,
             regrade: Path | None = None, *, fingerprint: _TargetFingerprint,
             warnings: Sequence[dict[str, object]] = ()) -> dict[str, object]:
        """Explicit authoring names one case. With a baseline, use its fixed development membership."""
        if regrade is not None and (case_id is None or baseline is None or execute):
            raise ValueError("--regrade requires --case and --baseline without --check-proofs")
        if case_id is None and baseline is None:
            raise ValueError("name one development --case or supply a --baseline directory")
        if self.contract is None or self.chosen is None:
            raise ValueError("test requires a valid contract and scored kinds")
        prior = _Baseline.load(baseline, self.target, self.contract, fingerprint) if baseline is not None else None
        journeys = self.contract.journey_kinds()
        cases = load_draft(draft, journeys, any(kind not in journeys for kind in self.chosen))
        selected = selected_kinds(self.contract, self.chosen, cases)
        visible = [c for c in cases if c.identifier in selected and (case_id is None or c.identifier == case_id)
                   and (prior is None or c.identifier in prior.cases)]
        if not visible:
            raise ValueError("no selected development case; check --case, --kind and --baseline")
        rows: dict[str, dict[str, object]] = {}
        histories = ({case.identifier: prior.history(case, selected[case.identifier], regrade) for case in visible}
                     if prior else {})
        counts: dict[str, Counter[str]] = {}
        findings = list(warnings)
        for case in visible:
            name = case.identifier
            kind = selected[name]
            findings.extend(_fixture_warnings(case))
            findings.extend(git_form_findings([case]))
            problems = probe_case_proofs(self.target, [case], self.contract.kinds, {name: kind}, execute=execute)
            findings.extend(problems)
            codes = {problem["code"] for problem in problems}
            missing = [mapping(item["data"])["side"] for item in problems if item["code"] == "case-proof-missing"]
            totals = counts.setdefault(kind, Counter({"cases": 0, "missing_pass": 0, "missing_fail": 0}))
            totals["cases"] += 1
            for side in missing:
                totals[f"missing_{side}"] += 1
            status = "checked" if execute else "not-checked"
            if codes - {"case-proof-missing"}:
                status = "error"
            elif not self.contract.grader(kind).argv:
                status = "unsupported"
            elif missing:
                status = "incomplete"
            history = histories.get(name, {"status": "not-recorded"})
            rows[name] = {"kind": kind, "controls": status, "missing": missing, "baseline": history,
                          "behavior": "not-tested", "requires_judge": self.contract.judged(kind)}
        ok = not any(p["severity"] == "error" for p in findings)
        if execute:
            ok = ok and all(row["controls"] == "checked" for row in rows.values())
        return {"ok": ok, "scope": "development", "live_calls": 0, "baseline_run": prior.run_id if prior else None,
                "cases": rows, "by_kind": counts, "findings": findings}
