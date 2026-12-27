"""The pure report of `need`: the family findings, the answer, the cost, the comparison, and the text."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from math import sqrt
from statistics import mean, stdev
from typing import cast

CEILING = 0.9
MIN_CASES = 3
TRIALS = 2
_STANDARD_ERRORS = 2
# The suite hash covers these settings.
SETTINGS: dict[str, object] = {"ceiling": CEILING, "min_cases": MIN_CASES, "standard_errors": _STANDARD_ERRORS, "trials": TRIALS}
# Float noise in a mean or an interval bound is not a difference.
_NOISE = 1e-9
_IDENTITY = (("suite", "suite_hash"), ("skill", "skill_hash"), ("engine", "engine_hash"), ("cli-version", "cli_version"))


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


def answer(rows: Sequence[Mapping[str, object]]) -> tuple[str, str]:
    """Return the answer of the first rule that matches the family rows, and the counts that decided it."""
    if not rows:
        return "unclear", "no family has a scored case"
    total = len(rows)
    families = _plural(total, "family", "families")
    findings = [row["finding"] for row in rows]
    unscored, better, worse = (findings.count(name) for name in ("unscored", "skill-better", "skill-worse"))
    if unscored:
        return "unclear", f"a control failed in {unscored} of {families}"
    if worse and not better:
        return "harmful", f"the skill is worse in {worse} of {families} and better in none"
    if worse:
        return "mixed", f"the skill is better in {better} and worse in {worse} of {families}"
    if all(_at_ceiling(cast(float, row["control_mean"])) for row in rows):
        return "not-needed", f"the control is at or above {CEILING} in {total} of {families}"
    if better:
        return "needed", f"the skill is better in {better} of {families} and worse in none"
    return "unclear", f"the skill is neither better nor worse in {total} of {families}"


def _reported(trials: Sequence[Mapping[str, object]], key: str) -> list[object]:
    return [trial[key] for trial in trials if trial[key] is not None]


def _passed(trials: Sequence[Mapping[str, object]], failure: str) -> dict[str, int]:
    return {"passed": sum(trial["status"] != failure for trial in trials), "total": len(trials)}


def cost(trials: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return the task tokens and dollars of each arm, their token ratio, and the controls that passed."""
    arms = {arm: [trial for trial in trials if trial["arm"] == arm] for arm in ("skill", "control")}
    tokens: dict[str, int | None] = {}
    spent: dict[str, object] = {}
    for arm, rows in arms.items():
        counted = cast(list[int], _reported(rows, "task_tokens"))
        dollars = cast(list[float], _reported(rows, "cost_usd"))
        tokens[arm] = sum(counted) if counted else None
        spent[arm] = {"task_tokens": tokens[arm], "usd": sum(dollars) if dollars else None}
    skill, control = tokens["skill"], tokens["control"]
    ratio = skill / control if skill is not None and control else None
    return spent | {"spend_ratio": ratio, "controls": {"presence": _passed(arms["skill"], "not-loaded"),
                                                        "absence": _passed(arms["control"], "control-contaminated")}}


def model_key(record: Mapping[str, object]) -> str:
    """Return the observed model of a record, or the requested model when the adapter reported none."""
    return cast(str, record.get("observed_model") or record["requested_model"])


def _findings(record: Mapping[str, object]) -> dict[str, str]:
    return {cast(str, row["family"]): cast(str, row["finding"]) for row in cast(list[Mapping[str, object]], record["families"])}


def compare(record: Mapping[str, object], earlier: Sequence[Mapping[str, object]]) -> dict[str, object] | None:
    """Compare with the newest earlier record of the same harness and another model, or return None.

    Only an equal suite hash and an equal skill hash make the difference a model change.
    """
    others = [old for old in earlier if old["harness"] == record["harness"] and model_key(old) != model_key(record)]
    if not others:
        return None
    newest = max(others, key=lambda old: cast(str, old["date"]))
    # A record with no value for a key, such as an unknown CLI version, shows no difference.
    differs = [name for name, key in _IDENTITY
               if None not in (newest.get(key), record.get(key)) and newest.get(key) != record.get(key)]
    comparable = "suite" not in differs and "skill" not in differs
    before, after = _findings(newest), _findings(record)
    families = [{"family": name, "earlier": before.get(name), "current": after.get(name)}
                for name in sorted(before.keys() | after.keys())] if comparable else []
    return {"against": {"model": model_key(newest), "date": newest["date"]}, "comparable": comparable,
            "differs": differs, "families": families}


def _number(value: object, spec: str = ".2f") -> str:
    return "-" if value is None else format(cast(float, value), spec)


def _spend(arm: str, spent: Mapping[str, object]) -> str:
    tokens = "unknown" if spent["task_tokens"] is None else spent["task_tokens"]
    dollars = "" if spent["usd"] is None else f" (${_number(spent['usd'], '.4f')})"
    return f"{arm} {tokens} task tokens{dollars}"


def _cost_line(record: Mapping[str, object]) -> str:
    spent = cast(Mapping[str, object], record["cost"])
    controls = cast(Mapping[str, Mapping[str, int]], record["controls"])
    arms = ", ".join(_spend(arm, cast(Mapping[str, object], spent[arm])) for arm in ("skill", "control"))
    ratio = "unknown" if spent["spend_ratio"] is None else _number(spent["spend_ratio"])
    passed = ", ".join(f"{name} {controls[name]['passed']} of {controls[name]['total']}" for name in ("presence", "absence"))
    return f"cost: {arms}, spend ratio {ratio}; controls passed: {passed}"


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


def render(record: Mapping[str, object], comparison: Mapping[str, object] | None) -> str:
    """Return the report text of a record and of its comparison with an earlier record."""
    lines = [_family_line(row) for row in cast(list[Mapping[str, object]], record["families"])]
    lines += [f"{record['answer']} on these cases: {record['reason']}", _cost_line(record)]
    skill_only = cast(list[str], record["skill_only"])
    if skill_only:
        lines.append(f"the skill arm also had: {', '.join(skill_only)}; the control arm had none")
    lines += [f"skipped {case['case_id']}: {case['reason']}" for case in cast(list[Mapping[str, str]], record["skipped"])]
    if comparison is not None:
        lines += _comparison_lines(record, comparison)
    return "\n".join(lines)
