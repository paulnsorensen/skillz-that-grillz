"""The `cases-too-easy` stop and the baseline state of a run record.

The stop carries the report that the seed measurement wrote. It makes no model call, and it claims no search,
no holdout result, no promotion, and no export.
"""
from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

from skillz_experiments._cases import MET_LEVEL, mapping
from skillz_experiments._redact import redact
from skillz_experiments._records import read
from skillz_experiments.gate import close
from skillz_experiments.run._outcomes import FIELD_LIMIT, TRUNCATED
from skillz_experiments.run._record_fields import criterion_levels
from skillz_experiments.run._stop import Stop

# The phases that never ran when the headroom pass stops the run. Export needs the phase `complete`.
NOT_RUN = {"search": "not-run", "holdout_gate": "not-run", "replay": "not-run", "export": "unavailable"}
REPORT_NAME = "report.json"


def _at_ceiling(item: Mapping[str, object], ceiling: float) -> bool:
    mean = cast(float, item["mean"])
    return mean >= ceiling or close(mean, ceiling)


def _family_label(name: str, item: Mapping[str, object]) -> str:
    return f"{name} ({item['split']}) mean {cast(float, item['mean']):.2f}"


def saturated_families(headroom: Mapping[str, object]) -> str:
    """Return each family of a recorded headroom block at or above its ceiling as `name (split) mean 0.97`."""
    ceiling = cast(float, headroom["ceiling"])
    families = [(name, mapping(item)) for name, item in mapping(headroom["families"]).items()]
    return "; ".join(_family_label(name, item) for name, item in families if _at_ceiling(item, ceiling))


def _cut(text: str) -> str:
    """Redact `text`, then cut it to `FIELD_LIMIT` characters with the `[truncated]` marker, as the proposer feedback does."""
    clean = redact(text)
    return clean if len(clean) <= FIELD_LIMIT else clean[:FIELD_LIMIT - len(TRUNCATED)] + TRUNCATED


def unmet_criteria(item: dict[str, object]) -> dict[str, dict[str, object]]:
    """Return the level and the cut reason of each criterion below `MET_LEVEL`, by the rule that export uses."""
    levels = criterion_levels(item)
    criteria = cast(dict[str, dict[str, object]], item.get("criteria"))
    return {name: {"level": level, "reason": _cut(str(criteria[name].get("reason", "")))}
            for name, level in levels.items() if level < MET_LEVEL}


def baseline_finished(record: dict[str, object]) -> bool:
    """Return True when the baseline is measured and the run is not approved for search.

    `plan_mode` stays the stored state. The `headroom` block marks the end of the measurement.
    """
    return record.get("plan_mode") == "baseline" and isinstance(record.get("headroom"), dict)


def too_easy_stop(record: dict[str, object], out: Path) -> Stop:
    """Explain the recorded veto without changing the saved baseline or opening a session."""
    headroom = mapping(record["headroom"])
    ceiling = cast(float, headroom["ceiling"])
    groups: dict[str, dict[str, list[str]]] = {
        split: {"passing": [], "failing": []} for split in ("train", "validation")}
    labels: dict[str, list[str]] = {"passing": [], "failing": []}
    for name, entry in mapping(headroom["families"]).items():
        item = mapping(entry)
        split = str(item["split"])
        if split not in groups:
            continue
        group = "passing" if _at_ceiling(item, ceiling) else "failing"
        groups[split][group].append(name)
        labels[group].append(_family_label(name, item))

    suite = "mixed" if labels["failing"] else "all-saturated"
    passing = "; ".join(labels["passing"])
    failing = "; ".join(labels["failing"]) or "none"
    split_advice = "move the passing families into their own regression suite; " if labels["failing"] else ""
    next_step = f"read the baseline report; {split_advice}to optimize, draft harder cases in a new run directory"
    message = (f"{suite} suite: the seed already scores at least {ceiling} on a family. "
               + f"Passing families: {passing}. Failing families: {failing}. "
               + f"{next_step}, then call run again")
    return Stop("cases-too-easy", message, {"next": next_step, "suite": suite, "family_groups": groups,
                                          "baseline": read(out / REPORT_NAME)})
