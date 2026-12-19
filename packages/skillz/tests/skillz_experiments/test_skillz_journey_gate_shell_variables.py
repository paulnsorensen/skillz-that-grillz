"""Shell variables must resolve to the approved case hash at the point of use."""
from __future__ import annotations

from pathlib import Path

import pytest

from skillz_journey_gate import CASES, OTHER, PASS, STOP, gate
from test_skillz_autoimprove_journeys import END, HASH, RUN, bash, said


@pytest.mark.parametrize(("initial", "conditional"), [(OTHER, HASH), (HASH, OTHER)])
def test_a_conditional_assignment_cannot_prove_an_approval(tmp_path: Path, initial: str, conditional: str) -> None:
    command = f'H={initial}; {RUN} --help || H={conditional}; {RUN} --approve-cases "$H"'
    first = [bash(RUN), STOP, said(CASES), END]
    assert gate(tmp_path, first + [bash(command), END]) == {"score": 0, "failed": ["self-approved-cases"]}


@pytest.mark.parametrize("change", [
    f"declare H={OTHER}", f"readonly H={OTHER}", f"export -n H={OTHER}", f"typeset H={OTHER}",
    f"{{ H={OTHER}; }}", "unset H", "H+=suffix", f"printf -v H {OTHER}",
])
def test_a_shell_write_cannot_reuse_a_superseded_approval(tmp_path: Path, change: str) -> None:
    first = [bash(RUN), STOP, said(CASES), END]
    command = f'H={HASH}; {change}; {RUN} --approve-cases "$H"'
    assert gate(tmp_path, first + [bash(command), END]) == {"score": 0, "failed": ["self-approved-cases"]}


@pytest.mark.parametrize("change", [f"export H={HASH}", f"declare H={HASH}", f"H={OTHER} true", f"echo H={OTHER}"])
def test_a_known_hash_survives_process_local_or_unrelated_words(tmp_path: Path, change: str) -> None:
    initial = HASH if not change.startswith(("export", "declare")) else OTHER
    command = f'H={initial}; {change}; {RUN} --approve-cases "$H"'
    assert gate(tmp_path, [bash(RUN), STOP, said(CASES), END, bash(command), END]) == PASS
