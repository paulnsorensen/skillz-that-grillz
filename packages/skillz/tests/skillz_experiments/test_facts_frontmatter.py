"""audit-facts reads only the frontmatter forms that it supports, and it fails closed on every other form."""
from __future__ import annotations

from pathlib import Path

import pytest
from test_facts import SIDECAR, USER_ONLY, find, make, run, skill

from skillz_experiments._frontmatter import read_fields

UNREADABLE = [
    ("escaped double-quoted key", '"ver\\"sion": 1\n'),
    ("escaped single-quoted key", "'foo''bar': 1\n"),
    ("unicode escape in a key", '"h\\u0069de": true\n'),
    ("dotted key", "foo.bar: 1\n"),
    ("numeric key", "123: 1\n"),
    ("explicit key", "? version\n: 1\n"),
    ("no space after the colon", "license:MIT\n"),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
@pytest.mark.parametrize("front", [case[1] for case in UNREADABLE], ids=[case[0] for case in UNREADABLE])
def test_an_unreadable_top_level_line_fails_the_syntax_check(front: str, tmp_path: Path,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(front)), capsys)
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("fail", 4)
    assert [c["id"] for c in checks if c["status"] == "fail"] == ["frontmatter.syntax"]


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
def test_children_of_an_unreadable_key_do_not_join_the_previous_field(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = skill("", description=">\n  Does a demo thing.\nfoo.bar:\n  child: " + "d" * 1100)
    checks = run(make(tmp_path, text), capsys)
    assert find(checks, "description.length")["detail"] == "19 of at most 1024 characters"
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("fail", 5)


@pytest.mark.ac("frontmatter-harness-neutral:AC-8")
def test_supported_forms_pass_the_syntax_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    front = ("# a comment\n\"license\": MIT\n'compatibility' : any\nmetadata:\n  author: x\n"
             "allowed-tools:\n- Read\n- Bash\nargument-hint:\n")
    checks = run(make(tmp_path, skill(front)), capsys)
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("pass", None)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


QUOTED_FLAGS = ['hide: "true"\n', "disable-model-invocation: 'true'\n", "hide: \"true\" # quoted\n"]


@pytest.mark.ac("frontmatter-harness-neutral:AC-9")
@pytest.mark.parametrize("front", QUOTED_FLAGS)
def test_a_quoted_true_is_a_string_and_not_a_user_only_flag(front: str, tmp_path: Path,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(front)), capsys)
    assert find(checks, "user-only.canonical-flag")["status"] == "not-applicable"
    assert find(checks, "model-policy.model-invoked")["status"] == "pass"
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


@pytest.mark.ac("frontmatter-harness-neutral:AC-9")
@pytest.mark.parametrize("value", ["true", "True", "TRUE", "true # plain"])
def test_a_plain_true_is_the_user_only_flag(value: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(f"disable-model-invocation: {value}\n"), {"agents/openai.yaml": SIDECAR}), capsys)
    assert find(checks, "user-only.canonical-flag")["status"] == "pass"


SIDECARS = [
    ("under interface", "interface:\n  allow_implicit_invocation: false\n", "fail", None),
    ("top level", "allow_implicit_invocation: false\n", "fail", None),
    ("nested below policy", "policy:\n  products:\n    allow_implicit_invocation: false\n", "fail", None),
    ("quoted false", "policy:\n  allow_implicit_invocation: 'false'\n", "fail", None),
    ("under policy", "interface:\n  display_name: x\npolicy:\n  allow_implicit_invocation: false\n", "pass", 4),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-10")
@pytest.mark.parametrize(("sidecar", "status", "line"), [case[1:] for case in SIDECARS], ids=[case[0] for case in SIDECARS])
def test_the_implicit_invocation_flag_counts_only_as_a_child_of_policy(
        sidecar: str, status: str, line: int | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill("disable-model-invocation: true\n"), {"agents/openai.yaml": sidecar}), capsys)
    hit = find(checks, "sidecar.implicit-invocation-off")
    assert (hit["status"], hit["line"]) == (status, line)


MODEL_FIELDS = [
    ("neither", "", "sets neither model nor effort"),
    ("model only", "model: sonnet\n", "sets model; hosts without these keys ignore them"),
    ("effort only", "effort: low\n", "sets effort; hosts without these keys ignore them"),
    ("both", "model: sonnet\neffort: low\n", "sets model and effort; hosts without these keys ignore them"),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-4")
@pytest.mark.parametrize("policy", ["model-invoked", "user-only"])
@pytest.mark.parametrize(("front", "detail"), [case[1:] for case in MODEL_FIELDS], ids=[case[0] for case in MODEL_FIELDS])
def test_model_and_effort_never_fail_the_model_policy(policy: str, front: str, detail: str, tmp_path: Path,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    user_only = policy == "user-only"
    files: dict[str, str | None] = {"agents/openai.yaml": SIDECAR} if user_only else {}
    checks = run(make(tmp_path, skill((USER_ONLY if user_only else "") + front), files), capsys)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []
    hit = find(checks, f"model-policy.{policy}")
    assert (hit["status"], hit["detail"]) == ("pass", detail)


@pytest.mark.ac("frontmatter-harness-neutral:AC-11")
def test_the_user_only_model_policy_reports_the_flag_that_applies(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill("disable-model-invocation: false\nhide: true\n")), capsys)
    hit = find(checks, "model-policy.user-only")
    assert (hit["status"], hit["line"]) == ("pass", 5)


@pytest.mark.ac("frontmatter-harness-neutral:AC-6")
def test_omp_hide_with_the_canonical_flag_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = skill("hide: true\ndisable-model-invocation: true\n")
    checks = run(make(tmp_path, text, {"agents/openai.yaml": SIDECAR}), capsys)
    hit = find(checks, "user-only.canonical-flag")
    assert (hit["status"], hit["line"]) == ("pass", 5)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


CONTINUED_FLAGS = [
    ("comment below the canonical flag", "disable-model-invocation: true\n  # User invocation only\nmodel: sonnet\n", "pass"),
    ("comment below hide", "hide: true\n  # catalog only\n", "fail"),
    ("plain true on the next line", "disable-model-invocation:\n  true\n", "pass"),
    ("comment after the key", "disable-model-invocation: # user only\n  true\n", "pass"),
    ("quoted true above a comment", 'disable-model-invocation: "true"\n  # quoted\n', "not-applicable"),
    ("quoted true on the next line", 'disable-model-invocation:\n  "true"\n', "not-applicable"),
    ("literal block scalar", "disable-model-invocation: |-\n  true\n", "not-applicable"),
    ("folded block scalar", "hide: >\n  true\n", "not-applicable"),
    ("plain scalar that continues", "disable-model-invocation: true\n  maybe\n", "not-applicable"),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-12")
@pytest.mark.parametrize(("front", "status"), [case[1:] for case in CONTINUED_FLAGS], ids=[case[0] for case in CONTINUED_FLAGS])
def test_a_comment_line_does_not_change_a_plain_flag(front: str, status: str, tmp_path: Path,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill(front), {"agents/openai.yaml": SIDECAR}), capsys)
    hit = find(checks, "user-only.canonical-flag")
    assert (hit["status"], hit["line"]) == (status, None if status == "not-applicable" else 4)
    assert find(checks, "model-policy.model-invoked")["status"] == ("pass" if status == "not-applicable" else "not-applicable")
    assert find(checks, "frontmatter.syntax")["status"] == "pass"


PARENTS = [
    ("comment after the parent", "policy: # invocation settings\n  allow_implicit_invocation: false\n", "pass", 2),
    ("double-quoted parent", '"policy":\n  allow_implicit_invocation: false\n', "pass", 2),
    ("single-quoted parent", "'policy' : # settings\n  allow_implicit_invocation: false\n", "pass", 2),
    ("no space after the child colon", "policy: # settings\n  allow_implicit_invocation:false\n", "fail", None),
    ("no space before the child comment", '"policy":\n  allow_implicit_invocation: false# comment\n', "fail", None),
    ("separated child comment", "'policy' : # settings\n  allow_implicit_invocation: false # user only\n", "pass", 2),
    ("another parent with a comment", "interface: # ui\n  allow_implicit_invocation: false\n", "fail", None),
    ("parent with a value", "policy: x\n  allow_implicit_invocation: false\n", "fail", None),
]


@pytest.mark.ac("frontmatter-harness-neutral:AC-13")
@pytest.mark.parametrize(("sidecar", "status", "line"), [case[1:] for case in PARENTS], ids=[case[0] for case in PARENTS])
def test_the_policy_parent_may_hold_a_comment_or_quotes(
        sidecar: str, status: str, line: int | None, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill("disable-model-invocation: true\n"), {"agents/openai.yaml": sidecar}), capsys)
    hit = find(checks, "sidecar.implicit-invocation-off")
    assert (hit["status"], hit["line"]) == (status, line)


@pytest.mark.ac("frontmatter-harness-neutral:AC-14")
def test_a_list_below_a_key_with_a_comment_belongs_to_the_key(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    front = 'paths: # scoped\n- "**/*.py"\n'
    fields, unreadable = read_fields(["---", *front.splitlines()], 3)
    assert (fields["paths"].block, unreadable) == ([(3, '- "**/*.py"')], [])
    checks = run(make(tmp_path, skill(front)), capsys)
    assert [c["id"] for c in checks if c["status"] == "fail"] == []


@pytest.mark.ac("frontmatter-harness-neutral:AC-14")
def test_a_list_below_a_key_with_a_value_fails_the_syntax_check(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    checks = run(make(tmp_path, skill('paths: scoped\n- "**/*.py"\n')), capsys)
    hit = find(checks, "frontmatter.syntax")
    assert (hit["status"], hit["line"]) == ("fail", 5)
