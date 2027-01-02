"""Refuse development comparisons without intact, compatible evidence."""
from __future__ import annotations

from pathlib import Path

import pytest
from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._cli import main as cli
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.run._compare_development import main
from skillz_experiments.run._record_fields import record_outcomes
from test_compare_development import comparison_args, pair as pair

pytestmark = pytest.mark.usefixtures("headroom_off", "cheap_record_writes")


@pytest.mark.ac("gh-915:AC-1")
@pytest.mark.ac("gh-915:AC-2")
def test_rejects_unverifiable_or_contaminated_inputs(pair: tuple[Path, Path], capsys: pytest.CaptureFixture[str]) -> None:
    args = comparison_args(*pair)
    candidate = pair[1]
    record = read(candidate / "run.json")
    index = read(candidate / DEVELOPMENT)

    def public_refusal(arguments: list[str] = args, field: str | None = None) -> None:
        assert cli(["compare", *arguments, "--json"]) == 1
        result = capsys.readouterr()
        assert not result.out and "PRIVATE" not in result.err and str(candidate) not in result.err
        error = mapping(loads_untrusted(result.err))
        if field:
            assert error["code"] == "comparison-mismatch" and error["data"] == {"field": field}
        else:
            assert error["code"] == "comparison-unavailable"

    def refused(arguments: list[str] = args, field: str | None = None) -> None:
        assert main(arguments) == 1
        result = capsys.readouterr()
        assert not result.out and result.err == "comparison unavailable\n"
        public_refusal(arguments, field)

    refused([*args[:-1], args[3]])
    refused([args[1], args[0], *args[2:]])
    for key in ("run_id", "contract_hash", "seed_hash", "target_hash"):
        write(candidate / DEVELOPMENT, index | {key: "PRIVATE"})
        refused()
    empty: dict[str, object] = {}
    for field in ("cases", "identity"):
        write(candidate / DEVELOPMENT, index | {field: empty})
        refused()
    write(candidate / DEVELOPMENT, index)
    write(candidate / "need.json", {"result": "PRIVATE"})
    refused()
    (candidate / "need.json").unlink()
    plan = mapping(record["trial_plan"])
    planned = mapping(plan["cases"])
    case_id = next(iter(planned))
    control = planned | {case_id: mapping(planned[case_id]) | {"control_prompt": "PRIVATE"}}
    changes: dict[str, object] = {
        "plan_mode": "search", "phase": "complete", "seed": {"SKILL.md": "changed"}, "harness": empty,
        "development_started": empty, "exposed": [], "target_hash": read(pair[0] / "run.json")["target_hash"],
        "val_policy": "subset", "run_id": "PRIVATE",
        "budget": mapping(record["budget"]) | {"approved": False},
        "partial": True, "selected_cases": ["PRIVATE"], "partial_finished": True, "case_review": record["reviewed_plan"],
        "trial_plan": plan | {"phase": "partial"}, "failure_code": "credential-changed",
        "preflight": mapping(record["preflight"]) | {"prerequisites": {"task": {"grader": "failed"}}},
    }
    for key, value in changes.items():
        write(candidate / "run.json", record | {key: value})
        refused()
    drift: dict[str, object] = {
        "engine_hash": "0" * 64, "reviewed_plan": "", "reviewed_graders": "0" * 64, "model": "another-model",
        "environment_hash": "0" * 64, "judge": empty, "dataset_hash": "0" * 64, "cases_hash": "0" * 64,
        "split_seed": 999, "judge_model": "PRIVATE", "adapter": "PRIVATE", "contract_hash": "0" * 64,
    }
    for field, value in drift.items():
        write(candidate / "run.json", record | {field: value})
        refused(field=field)
    for options, field in (({"effort": "high"}, "effort"), ({"sandbox_read": ["PRIVATE"]}, "harness_options")):
        write(candidate / "run.json", record | {"harness_options": options})
        refused(field=field)
    for update in ({"repeats": 1}, {"roles": empty}, {"cases": empty}, {"cases": control}):
        write(candidate / "run.json", record | {"trial_plan": plan | update})
        refused()
    harness = mapping(record["harness"])
    for key in ("effort", "adapter", "fingerprint", "model"):
        changed = harness | {"task": mapping(harness["task"]) | {key: "0" * 64 if key == "fingerprint" else "high"}}
        write(candidate / "run.json", record | {"harness": changed})
        refused(field="harness" if key == "fingerprint" else key)
    original = record_outcomes(record)
    for outcomes in (original[1:], [original[0] | {"criteria": empty}, *original[1:]]):
        write(candidate / "run.json", record | {"outcomes": outcomes})
        public_refusal()
    for update in ({"repeat": False}, {"split": "holdout"}, {"case_id": "PRIVATE"}, {"arm": "replay"},
                   {"candidate_hash": "0" * 64}, {"case_hash": "0" * 64}, {"score": 0},
                   {"decision_counts": {"PRIVATE": 1}}, {"loaded": False}, {"status": "evaluation-failed"}):
        write(candidate / "run.json", record | {"outcomes": [original[0] | update, *original[1:]]})
        refused()
    write(candidate / "run.json", record | {"outcomes": [*original, original[0]]})
    refused()
    write(candidate / "run.json", record)
    name = next(iter(mapping(index["cases"])))
    for update in ({"split": "holdout"}, {"key": "0" * 64}, {"scores": [1]}, {"scores": [True, 1]}):
        cases = mapping(index["cases"]).copy()
        cases[name] = mapping(cases[name]) | update
        write(candidate / DEVELOPMENT, index | {"cases": cases})
        refused()
    _ = (candidate / DEVELOPMENT).write_text('{"cases":{"PRIVATE":1},"cases":{}}')
    refused()
