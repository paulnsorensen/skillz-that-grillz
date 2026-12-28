"""The warnings about a weak search: the editable share, the saturated families, and a small case set (gh-771).

The search budget stops show them before the budget question. No warning refuses the run, and none makes a model call.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from skillz_experiments._candidate import NEW_CLI, WEDGE_PREFIX
from skillz_experiments._cases import Case
from skillz_experiments._new_cli import offload_sites
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.gate import close
from skillz_experiments.run._baseline import saturated_families
from skillz_experiments.run._baseline_pass import development_tokens
from skillz_experiments.run._outcomes import mean_tokens
from skillz_experiments.run._resume import AUTO_TOKEN_THRESHOLDS, frozen_statistics

# A token holds about four characters of English text, so the editable text holds about `editable_chars / 4` tokens.
CHARS_PER_TOKEN = 4
# The GEPA FAQ says "Aim for 30-300 examples" for the train and validation cases of a search.
MINIMUM_SEARCH_CASES = 30


def token_opportunity(record: dict[str, object], cases: Sequence[Case], files: Mapping[str, str],
                      editable: Sequence[str], edit: str) -> tuple[bool, str]:
    """Find a plausible, not proven, saving inside the frozen edit boundary."""
    task = development_tokens(record, cases)
    if task is None:
        return False, "the seed lacks complete positive development task-token counts"
    if record.get("val_policy") != "full" or any(case.journey is not None for case in cases):
        return False, "the default requires ordinary tasks and full validation"
    sites = offload_sites(files, editable)
    helper = any(name.startswith((WEDGE_PREFIX, "scripts/")) and not name.endswith("/__init__.py") for name in editable)
    if sites and edit == "prose+cli" and (NEW_CLI in editable or helper):
        path, line = sites[0]["path"], sites[0]["line"]
        return True, f"possible fixed step at {path}:{line}; prefer an available fromargs command"
    prose = sum(len(files[name]) for name in editable if name.endswith(".md")) / CHARS_PER_TOKEN
    share = prose / task
    if share >= AUTO_TOKEN_THRESHOLDS["min_token_saving"] or close(share, AUTO_TOKEN_THRESHOLDS["min_token_saving"]):
        return True, f"editable prose is about {share:.2%} of mean uncached task tokens"
    if sites:
        return False, "a possible fixed step has no editable helper or fromargs target in this run; see preview.offload"
    return False, "editable prose is too small and no usable fixed-step opportunity was found"


def search_warnings(record: Mapping[str, object], cases: Sequence[Case], chars: int, *, tokens: bool,
                    saving: float | None = None) -> list[str]:
    """Return the weak-search warnings of `record` for the eligible `cases` and `chars` editable characters.

    With `tokens`, the token objective, the editable-share and the saturated-family warnings also apply.
    """
    if tokens and saving is None:
        saving = frozen_statistics(dict(record)).min_token_saving
    found = [_editable_share(record, chars, saving), _saturated(record)] if tokens else []
    found.append(_case_count(cases))
    return [text for text in found if text is not None]


def _seed_tokens(record: Mapping[str, object]) -> float | None:
    """Return the mean task tokens of the seed train and validation outcomes, or None when no count is known.

    `approve_search` runs before any search candidate, so each train and validation outcome is a seed outcome.
    """
    outcomes = record.get("outcomes")
    items = cast(list[object], outcomes) if isinstance(outcomes, list) else []
    rows = [cast(dict[str, object], item) for item in items if isinstance(item, dict)]
    counts = [task_tokens(row) for row in rows
              if row.get("split") in ("train", "validation") and row.get("status") != "evaluation-failed"]
    return mean_tokens([count for count in counts if count is not None])


def _editable_share(record: Mapping[str, object], chars: int, saving: float | None) -> str | None:
    task = _seed_tokens(record)
    if saving is None or not task:
        return None
    editable = chars / CHARS_PER_TOKEN
    ceiling = editable / task
    if ceiling >= saving or close(ceiling, saving):
        return None
    return (f"the editable text holds about {editable:.0f} tokens and a seed task uses a mean of {task:.0f} task tokens; "
            + f"a candidate that deletes all editable text saves at most {ceiling:.2%}, below min_token_saving {saving}; "
            + "the saving must come from fewer task steps, not from shorter text")


def _saturated(record: Mapping[str, object]) -> str | None:
    headroom = record.get("headroom")
    if not isinstance(headroom, dict) or cast(dict[str, object], headroom).get("verdict") != "too-easy":
        return None
    block = cast(dict[str, object], headroom)
    return (f"the seed already scores at least {block['ceiling']} on {saturated_families(block)}; the token objective "
            + "continues, but on these families a candidate can only keep the quality at fewer tokens")


def _case_count(cases: Sequence[Case]) -> str | None:
    count = sum(case.split in ("train", "validation") for case in cases)
    if count >= MINIMUM_SEARCH_CASES:
        return None
    return (f"the search has {count} train and validation cases, fewer than {MINIMUM_SEARCH_CASES}; the GEPA FAQ says "
            + "\"Aim for 30-300 examples\"; a small case set can overfit; to search on more cases, draft them in a new "
            + "run directory")
