"""The pure report of `need`: the family findings, the answer, the cost, the comparison, and the text."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import sqrt
from statistics import mean, stdev
from typing import cast

CEILING = 0.9
MIN_CASES = 3
TRIALS = 2
ROUTE_TRIALS = 3
_Z = 1.96
# The suite hash of a run with a routing probe covers these settings.
ROUTE_SETTINGS: dict[str, object] = {"trials": ROUTE_TRIALS, "z": _Z}
_STANDARD_ERRORS = 2
# A control trial that touched a skill runs again this many times. Only the last attempt can be scored.
CONTROL_RETRIES = 1
# The suite hash covers these settings.
SETTINGS: dict[str, object] = {"ceiling": CEILING, "min_cases": MIN_CASES, "standard_errors": _STANDARD_ERRORS, "trials": TRIALS,
                               "control_retries": CONTROL_RETRIES}
# Float noise in a mean or an interval bound is not a difference.
_NOISE = 1e-9
_IDENTITY = (("suite", "suite_hash"), ("skill", "skill_hash"), ("judge", "judge_model"), ("engine", "engine_hash"),
             ("effort", "effort"), ("cli-version", "cli_version"))
# No value is a value for these: the run used the default, or a judge that no model name describes.
_SETTINGS_OF_A_RUN = frozenset({"judge_model", "effort"})


def _case_mean(trials: Sequence[Mapping[str, object]], case: str, arm: str) -> float:
    return mean(cast(float, trial["score"]) for trial in trials if trial["case_id"] == case and trial["arm"] == arm)


def _at_ceiling(value: float) -> bool:
    return value >= CEILING - _NOISE


def _finding(cases: int, control: float, skill: float, effect: float, interval: list[float] | None) -> str:
    if interval is not None and (interval[0] > _NOISE or interval[1] < -_NOISE):
        return "skill-better" if effect > 0 else "skill-worse"
    if _at_ceiling(control) and _at_ceiling(skill):
        return "saturated"
    if control == 0 and skill == 0:
        return "floor"
    return "too-few-cases" if cases < MIN_CASES else "no-difference-detected"


def _family_row(family: str, trials: Sequence[Mapping[str, object]]) -> dict[str, object]:
    cases = sorted({cast(str, trial["case_id"]) for trial in trials})
    row: dict[str, object] = {"family": family, "cases": len(cases), "control_mean": None, "skill_mean": None,
                              "effect": None, "interval": None, "finding": "unscored"}
    if any(trial["status"] != "scored" for trial in trials):
        return row
    control = [_case_mean(trials, case, "control") for case in cases]
    skill = [_case_mean(trials, case, "skill") for case in cases]
    effects = [with_skill - without for with_skill, without in zip(skill, control, strict=True)]
    effect = mean(effects)
    interval = None
    if len(cases) >= MIN_CASES:
        half = _STANDARD_ERRORS * stdev(effects) / sqrt(len(cases))
        interval = [effect - half, effect + half]
    return row | {"control_mean": mean(control), "skill_mean": mean(skill), "effect": effect, "interval": interval,
                  "finding": _finding(len(cases), mean(control), mean(skill), effect, interval)}


def family_rows(trials: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """Return one row for each family, in family order. The unit of each mean and of the interval is the case."""
    families: dict[str, list[Mapping[str, object]]] = {}
    for trial in trials:
        families.setdefault(cast(str, trial["family"]), []).append(trial)
    return [_family_row(name, families[name]) for name in sorted(families)]


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _failed_control(controls: Mapping[str, Mapping[str, int]]) -> str:
    failed = [kind for kind, counts in controls.items() if counts["passed"] < counts["total"]]
    named = " and ".join(f"{'an' if kind == 'absence' else 'a'} {kind}" for kind in failed)
    return f"{named or 'a'} control failed"


def answer(rows: Sequence[Mapping[str, object]],
           controls: Mapping[str, Mapping[str, int]] | None = None) -> tuple[str, str]:
    """Return the answer of the first rule that matches the family rows, and the counts that decided it.

    `controls` holds the passed and total counts of each kind of control, to name the kind that failed.
    """
    if not rows:
        return "unclear", "no family has a scored case"
    total = len(rows)
    families = _plural(total, "family", "families")
    findings = [row["finding"] for row in rows]
    unscored, better, worse = (findings.count(name) for name in ("unscored", "skill-better", "skill-worse"))
    if unscored:
        return "unclear", f"{_failed_control(controls or {})} in {unscored} of {families}"
    if worse and not better:
        return "harmful", f"the skill is worse in {worse} of {families} and better in none"
    if worse:
        return "mixed", f"the skill is better in {better} and worse in {worse} of {families}"
    if all(_at_ceiling(cast(float, row["control_mean"])) for row in rows):
        return "not-needed", f"the control is at or above {CEILING} in {total} of {families}"
    if better:
        return "needed", f"the skill is better in {better} of {families} and worse in none"
    return "unclear", f"the skill is neither better nor worse in {total} of {families}"


def _total(trials: Sequence[Mapping[str, object]], key: str) -> float | None:
    values = [trial[key] for trial in trials]
    return sum(cast(list[float], values)) if values and None not in values else None


def _passed(trials: Sequence[Mapping[str, object]], *failures: str) -> dict[str, int]:
    return {"passed": sum(trial["status"] not in failures for trial in trials), "total": len(trials)}


def cost(trials: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return the task tokens and dollars of each arm, their token ratio, and the controls that passed.

    This covers the task calls of the trials without the voided attempts, because the ratio compares the arms on equal
    work. The spend of the whole run is a second number, `cost.run` of the record.
    The controls are presence (the skill arm ran the skill), absence (the control arm touched no skill), and
    grading (the grader reached a verdict). Grading counts only the trials that passed their arm control.
    A total is None unless each trial of the arm reports the value: a part of the spend is not the spend.
    """
    arms = {arm: [trial for trial in trials if trial["arm"] == arm] for arm in ("skill", "control")}
    tokens: dict[str, float | None] = {}
    spent: dict[str, object] = {}
    for arm, rows in arms.items():
        tokens[arm] = _total(rows, "task_tokens")
        spent[arm] = {"task_tokens": tokens[arm], "usd": _total(rows, "cost_usd")}
    skill, control = tokens["skill"], tokens["control"]
    ratio = skill / control if skill is not None and control else None
    graded = [trial for trial in trials if trial["status"] in ("scored", "grader-failed")]
    return spent | {"spend_ratio": ratio, "controls": {
        "presence": _passed(arms["skill"], "not-loaded", "helper-skipped"),
        "absence": _passed(arms["control"], "control-contaminated"),
        "grading": _passed(graded, "grader-failed")}}


def model_key(record: Mapping[str, object]) -> str:
    """Return the observed model of a record, or the requested model when the adapter reported none."""
    return cast(str, record.get("observed_model") or record["requested_model"])


def selection_key(record: Mapping[str, object]) -> tuple[frozenset[str], frozenset[str]]:
    """Return the kinds and exact case set of a checked record, independent of order."""
    return frozenset(cast(list[str], record["kinds"])), frozenset(cast(list[str], record["case_ids"]))


def _findings(record: Mapping[str, object]) -> dict[str, str]:
    return {cast(str, row["family"]): cast(str, row["finding"]) for row in cast(list[Mapping[str, object]], record["families"])}


def compare(record: Mapping[str, object], earlier: Sequence[Mapping[str, object]]) -> dict[str, object] | None:
    """Compare with the newest record of another model on the same harness, kinds, and case set.

    Only an equal suite hash and skill hash make the difference a model change. Another judge model, effort, engine,
    or host CLI version is named, because the built-in judge follows the task model.
    """
    selection = selection_key(record)
    others = [old for old in earlier if old["harness"] == record["harness"] and selection_key(old) == selection
              and model_key(old) != model_key(record)]
    if not others:
        return None
    newest = max(others, key=lambda old: cast(str, old["date"]))
    # A record with no value for a key, such as an unknown CLI version, shows no difference, except for a setting.
    differs = [name for name, key in _IDENTITY if newest.get(key) != record.get(key)
               and (key in _SETTINGS_OF_A_RUN or None not in (newest.get(key), record.get(key)))]
    comparable = not {"suite", "skill"} & set(differs)
    before, after = _findings(newest), _findings(record)
    families = [{"family": name, "earlier": before.get(name), "current": after.get(name)}
                for name in sorted(before.keys() | after.keys())] if comparable else []
    result: dict[str, object] = {"against": {"model": model_key(newest), "date": newest["date"]},
                                 "comparable": comparable, "differs": differs, "families": families}
    old_routing = cast(Mapping[str, object], newest.get("routing", {}))
    new_routing = cast(Mapping[str, object], record.get("routing", {}))
    if old_routing.get("status") == new_routing.get("status") == "measured":
        routing_differs = [name for name, key in (("catalog", "catalog_hash"), ("prompt set", "prompt_hash"))
                           if old_routing.get(key) != new_routing.get(key)]
        if routing_differs:
            result["routing_differs"] = routing_differs
        result["routing_dates"] = {"earlier": old_routing.get("date"), "current": new_routing.get("date")}
    return result


def _number(value: object, spec: str = ".2f") -> str:
    return "-" if value is None else format(cast(float, value), spec)


def _spend(arm: str, spent: Mapping[str, object]) -> str:
    tokens = "unknown" if spent["task_tokens"] is None else spent["task_tokens"]
    dollars = "" if spent["usd"] is None else f" (${_number(spent['usd'], '.4f')})"
    return f"{arm} {tokens} task tokens{dollars}"


def _cost_lines(record: Mapping[str, object]) -> list[str]:
    spent = cast(Mapping[str, object], record["cost"])
    controls = cast(Mapping[str, Mapping[str, int]], record["controls"])
    arms = ", ".join(_spend(arm, cast(Mapping[str, object], spent[arm])) for arm in ("skill", "control"))
    ratio = "unknown" if spent["spend_ratio"] is None else _number(spent["spend_ratio"])
    passed = ", ".join(f"{name} {counts['passed']} of {counts['total']}" for name, counts in controls.items())
    run = cast(Mapping[str, object], spent["run"])
    total = "unknown" if run["usd"] is None else f"${_number(run['usd'], '.4f')}"
    return [f"arm cost (task calls of the trials, without voided attempts): {arms}, spend ratio {ratio}; controls passed: {passed}",
            f"run cost (every preflight, task, simulator, judge, and routing call): {total}; "
            + f"{run['priced_calls']} of {run['calls']} calls reported a cost"]


def _comparison_lines(record: Mapping[str, object], comparison: Mapping[str, object]) -> list[str]:
    model = cast(Mapping[str, str], comparison["against"])["model"]
    differs = ", ".join(cast(list[str], comparison["differs"]))
    if not comparison["comparable"]:
        return [f"not comparable as a model change with {model}: {differs} differs"]
    lines = [f"model change from {model} to {model_key(record)}"]
    lines += [f"  {row['family']}: {row['earlier'] or 'none'} -> {row['current'] or 'none'}"
              for row in cast(list[Mapping[str, str | None]], comparison["families"])]
    return [*lines, f"also differs: {differs}"] if differs else lines


def _family_line(row: Mapping[str, object]) -> str:
    cases = _plural(cast(int, row["cases"]), "case", "cases")
    means = f"control {_number(row['control_mean'])}, skill {_number(row['skill_mean'])}"
    return f"{row['family']}: {cases}, {means}, effect {_number(row['effect'], '+.2f')}, {row['finding']}"


def wilson(starts: int, trials: int) -> tuple[float, float]:
    """Return the 95% Wilson score interval of `starts` in `trials`, with at least one trial."""
    share, spread = starts / trials, _Z * _Z / trials
    centre = (share + spread / 2) / (1 + spread)
    half = _Z * sqrt(share * (1 - share) / trials + spread / (4 * trials)) / (1 + spread)
    return max(0.0, centre - half), min(1.0, centre + half)


def rate(starts: int, trials: int) -> dict[str, object]:
    """Return the counts of one class of routing prompts, their rate, and its interval. No trial gives no rate."""
    low, high = wilson(starts, trials) if trials else (None, None)
    return {"starts": starts, "trials": trials, "rate": starts / trials if trials else None, "low": low, "high": high}


def _rate_text(counts: Mapping[str, object]) -> str:
    if not counts["trials"]:
        return "no prompts"
    bounds = f"{_number(counts['low'])} to {_number(counts['high'])}"
    return f"{_number(counts['rate'])} ({counts['starts']} of {counts['trials']}, {bounds})"


def named_checks(checks: Sequence[Mapping[str, str]]) -> str:
    """Name each check as `kind/name`."""
    return ", ".join(f"{check['kind']}/{check['check']}" for check in checks)


def _routing_line(routing: Mapping[str, object]) -> str:
    if routing["status"] == "failed":
        return f"routing: failed, {routing['reason']}: {' '.join(str(routing['message']).split())}"
    if routing["status"] != "measured":
        return f"routing: {routing['status']}, {routing['reason']}"
    line = (f"routing: recall {_rate_text(cast(Mapping[str, object], routing['recall']))}, "
            + f"false starts {_rate_text(cast(Mapping[str, object], routing['false_start']))}, "
            + f"catalog {_plural(cast(int, routing['catalog_size']), 'skill', 'skills')}")
    skipped = cast(list[str], routing["skipped_siblings"])
    return line + f", skipped siblings {', '.join(skipped)}" if skipped else line


def render(record: Mapping[str, object], comparison: Mapping[str, object] | None) -> str:
    """Return the report text of a record and of its comparison with an earlier record."""
    lines = [_family_line(row) for row in cast(list[Mapping[str, object]], record["families"])]
    lines += [f"{record['answer']} on these cases: {record['reason']}", *_cost_lines(record)]
    if "routing" in record:
        lines.append(_routing_line(cast(Mapping[str, object], record["routing"])))
    skill_only = cast(list[str], record["skill_only"])
    if skill_only:
        lines.append(f"the skill arm also had: {', '.join(skill_only)}; the control arm had none")
    if dropped := cast("list[Mapping[str, str]] | None", record.get("dropped_checks")):
        lines.append(f"checks left out of the score: {named_checks(dropped)}")
    lines += [f"skipped {case['case_id']}: {case['reason']}" for case in cast(list[Mapping[str, str]], record["skipped"])]
    if comparison is not None:
        lines += _comparison_lines(record, comparison)
        model = cast(Mapping[str, str], comparison["against"])["model"]
        if dates := cast("Mapping[str, str | None] | None", comparison.get("routing_dates")):
            lines.append(f"routing measurements: {model} at {dates['earlier'] or 'unknown date'}, "
                         + f"{model_key(record)} at {dates['current'] or 'unknown date'}")
        if differs := cast("list[str] | None", comparison.get("routing_differs")):
            lines.append(f"routing line not comparable with {model}: {', '.join(differs)} differs")
    return "\n".join(lines)
