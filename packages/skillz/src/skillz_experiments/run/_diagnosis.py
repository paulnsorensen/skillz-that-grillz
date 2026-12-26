"""Project development evidence. Do not infer task actions from the wording of a judge's reason."""
from __future__ import annotations

from skillz_experiments._cases import MET_LEVEL, Case, case_criteria, mapping
from skillz_experiments.run._baseline import unmet_criteria
from skillz_experiments.run._record_fields import judged_levels


def _cause(name: str, levels: dict[str, int]) -> str:
    """Use only explicit, paired observations. Partial marks do not establish what happened."""
    role, _, key = name.partition(".")
    if not key or levels[name] != 1:
        return "unknown"
    if role == "check":
        return "check-failed-or-missing"
    if role == "explain" and levels.get(f"check.{key}") == MET_LEVEL:
        return "check-not-explained"
    if role == "deliverable" and levels.get(f"verified.{key}") == MET_LEVEL:
        return "incorrect-deliverable"
    return "unknown"


def attempt(case: Case, item: dict[str, object]) -> dict[str, object]:
    """Keep the original scores separate from repair advice; a grader fault proves no defect."""
    scores = mapping(item.get("scores", {}))
    result: dict[str, object] = {"score": item["score"], "scores": scores, "unmet": unmet_criteria(item)}
    if item.get("status") or item.get("gate_fault"):
        return result | {"diagnosis": "unknown", "status": item.get("status"), "gate_fault": item.get("gate_fault")}
    if "judge" not in scores:
        return result | {"diagnosis": "passed" if scores.get("command") == item["score"] == 1 else "unknown"}
    levels = judged_levels(case_criteria(case.expected, case.identifier), item)
    if levels is None:
        return result | {"diagnosis": "unknown"}
    causes = {name: _cause(name, levels) for name, level in levels.items() if level < MET_LEVEL}
    return result | {"diagnosis": causes or "passed", "levels": levels}
