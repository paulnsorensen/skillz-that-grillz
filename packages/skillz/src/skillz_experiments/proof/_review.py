"""Review inputs shared by offline planning and the pre-spend recheck."""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from skillz_experiments._cases import CodedError
from skillz_experiments._contract import LOCATION, Contract
from skillz_experiments._intake import IntakeCase
from skillz_experiments._records import approval_digest, grader_fingerprint
from skillz_experiments.proof._probe import ProofDigests


def command_fingerprint(contract: Contract, cases: Sequence[IntakeCase]) -> str | None:
    return grader_fingerprint({case.kind: contract.grader(case.kind).argv for case in cases
                               if case.scored and contract.grader(case.kind).argv})


def review_finding(error: CodedError) -> dict[str, object]:
    return {"code": error.code, "severity": "error", "file": LOCATION, "pointer": "", "message": str(error),
            "fix": "restore the checked grader or repeat plan --multi-pass"}


def needs_human_review(contract: Contract, case: IntakeCase) -> bool:
    return case.scored and (not contract.grader(case.kind).argv or contract.judged(case.kind))


def review_digest(contract: Contract, cases: Sequence[IntakeCase], controls: Mapping[str, ProofDigests],
                  graders: str | None) -> str:
    # Sign-off is review metadata, not part of the frozen case or the ordinary case hash.
    return approval_digest({"contract": contract.identity, "examples": controls,
                            **({"graders": graders} if graders is not None else {}),
                            "cases": [case.data() | {"proof": case.proof}
                                      | ({"human_review": case.human_review} if case.human_review is not None else {})
                                      for case in cases]})
