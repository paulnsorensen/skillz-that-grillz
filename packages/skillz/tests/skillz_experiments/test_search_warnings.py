"""The search warnings about the editable share, the saturated families, and a small case set (gh-771)."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._candidate import candidate_files
from skillz_experiments._records import read, write
from skillz_experiments.gate import Statistics
from skillz_experiments.run._edit_plan import editable_chars
from skillz_experiments.run._search_warnings import search_warnings

from test_search_objective import (
    TOKENS, Approver, Drafter, Maker, _measured, _record, _stop)  # pyright: ignore[reportPrivateUsage]

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


def _warnings(data: dict[str, object]) -> list[str]:
    return cast(list[str], data.get("search_warnings", []))


def _with_task_tokens(out: Path, tokens: int) -> None:
    """Give each seed train and validation outcome a task usage of `tokens` uncached input tokens."""
    record = read(out / "run.json")
    for item in cast(list[dict[str, object]], record["outcomes"]):
        if item.get("split") in ("train", "validation"):
            item["usage"] = {"input_tokens": tokens + 50, "cached_input_tokens": 50, "output_tokens": 0}
    write(out / "run.json", record)


def _search_cases(out: Path) -> int:
    cases = cast(list[dict[str, object]], read(out / "cases.json")["cases"])
    return sum(case["split"] in ("train", "validation") for case in cases)


@pytest.mark.ac("gh-771:AC-1")
@pytest.mark.ac("gh-771:AC-5")
def test_a_token_search_warns_when_the_editable_text_cannot_reach_min_token_saving(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals, statistics=TOKENS)
    _with_task_tokens(out, 250_000)
    record = _record(out)
    editable = editable_chars(candidate_files(cast(object, record["seed"])), cast(list[str], record["editable"])) / 4
    before = state.invokes
    asked = _stop(target, out, objective="tokens")
    assert asked.code == "budget-unapproved"
    share = [text for text in _warnings(asked.data) if "editable text" in text]
    assert len(share) == 1, asked.data
    assert f"about {editable:.0f} tokens" in share[0] and "250000 task tokens" in share[0]
    assert f"at most {editable / 250_000:.2%}" in share[0] and "min_token_saving 0.3" in share[0]
    assert "fewer task steps" in share[0]
    assert state.invokes == before


@pytest.mark.ac("gh-771:AC-2")
def test_no_editable_share_warning_at_or_above_the_saving_or_without_a_task_token_count(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, _state = _measured(tmp_path, make_target, write_draft, approvals, statistics=TOKENS)
    unknown = _stop(target, out, objective="tokens")
    assert unknown.code == "budget-unapproved"
    assert not [text for text in _warnings(unknown.data) if "editable text" in text]
    _with_task_tokens(out, 250_000)
    quality = _stop(target, out, objective="quality")
    assert not [text for text in _warnings(quality.data) if "editable text" in text]
    _with_task_tokens(out, 10)
    reached = _stop(target, out, objective="tokens")
    assert reached.code == "budget-unapproved"
    assert not [text for text in _warnings(reached.data) if "editable text" in text]


@pytest.mark.ac("gh-771:AC-2")
def test_the_editable_share_ceiling_divides_the_characters_exactly_so_the_threshold_gives_no_warning() -> None:
    """Six characters hold 1.5 tokens: over 5 task tokens that is a ceiling of exactly 0.3, not 1 / 5."""
    def record(tokens: int) -> dict[str, object]:
        usage = {"input_tokens": tokens, "cached_input_tokens": 0, "output_tokens": 0}
        return {"statistics": Statistics(min_token_saving=0.3).data(),
                "outcomes": [{"split": split, "usage": usage} for split in ("train", "validation")]}

    assert not [text for text in search_warnings(record(5), [], 6, tokens=True) if "editable text" in text]
    below = [text for text in search_warnings(record(6), [], 6, tokens=True) if "editable text" in text]
    assert len(below) == 1 and "at most 25.00%" in below[0]


@pytest.mark.ac("gh-771:AC-3")
@pytest.mark.ac("gh-771:AC-5")
def test_a_token_search_on_saturated_families_names_them_and_reaches_the_candidate_floor(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals, families=12, statistics=TOKENS,
                                   saturate=True)
    headroom = cast(dict[str, object], _record(out)["headroom"])
    assert headroom["verdict"] == "too-easy"
    before = state.invokes
    stopped = _stop(target, out, objective="tokens")
    assert stopped.code == "search-underpowered"
    easy = [text for text in _warnings(stopped.data) if "already scores" in text]
    assert len(easy) == 1, stopped.data
    families = cast(dict[str, dict[str, object]], headroom["families"])
    named = [f"{name} (train) mean 1.00" for name, item in families.items() if item["split"] == "train"]
    assert named and all(text in easy[0] for text in named)
    assert not [name for name, item in families.items() if item["split"] == "validation" and f"{name} (" in easy[0]]
    assert state.invokes == before and _record(out)["plan_mode"] == "baseline"


@pytest.mark.ac("gh-771:AC-4")
@pytest.mark.ac("gh-771:AC-5")
def test_a_search_with_fewer_than_thirty_cases_warns_with_the_count_and_still_approves(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals)
    count, before = _search_cases(out), state.invokes
    assert count < 30
    asked = _stop(target, out)
    assert asked.code == "budget-unapproved"
    small = [text for text in _warnings(asked.data) if "Aim for 30-300 examples" in text]
    assert len(small) == 1 and f"{count} train and validation cases" in small[0]
    calls = cast(dict[str, int], asked.data["estimate"])["calls"]
    assert _stop(target, out, approve_budget=calls).code == "live-required"
    assert _record(out)["plan_mode"] == "search" and state.invokes == before


@pytest.mark.ac("gh-771:AC-4")
def test_a_search_with_thirty_or_more_cases_has_no_case_count_warning(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, _state = _measured(tmp_path, make_target, write_draft, approvals, families=30)
    assert _search_cases(out) >= 30
    stopped = _stop(target, out)
    assert stopped.code in ("budget-unapproved", "search-underpowered")
    assert not [text for text in _warnings(stopped.data) if "Aim for 30-300 examples" in text]
