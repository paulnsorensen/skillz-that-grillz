#!/usr/bin/env python3
"""Unit tests for validate_skills.py."""
from __future__ import annotations

import io
import os
import re
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import cast

import pytest
from skillz_experiments._facts import ALLOWED_KEYS as FACTS_KEYS
from skillz_experiments._facts import audit_facts
from typing_extensions import override

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import validate_skills  # noqa: E402

LAYOUT = SCRIPT_DIR.parents[1] / "skills/skillz/references/harness-layout.md"


def matrix_keys() -> set[str]:
    """Return the frontmatter keys that the first column of the harness-layout matrix lists."""
    matrix = re.search(r"^## Frontmatter matrix.*?(?=^## )", LAYOUT.read_text(encoding="utf-8"), re.M | re.S)
    assert matrix is not None
    keys: set[str] = set()
    for row in [line for line in matrix[0].splitlines() if line.startswith("|")][2:]:
        spans: list[str] = re.findall(r"`([^`]+)`", row.strip("|").split("|")[0])
        keys |= {span.split(":")[0].split(" ")[0] for span in spans if not span.startswith("$")}
    return keys

VALID_BODY = """---
name: {name}
description: a test skill
license: MIT
---

body
"""


class ValidateSkillsTest(unittest.TestCase):
    # unittest assigns these in setUp before it calls each test.
    _cwd: Path  # pyright: ignore[reportUninitializedInstanceVariable]
    tmpdir: Path  # pyright: ignore[reportUninitializedInstanceVariable]

    @override
    def setUp(self) -> None:
        self._cwd = Path.cwd()
        self.tmpdir = Path(tempfile.mkdtemp(prefix="validate-skills-"))
        self.addCleanup(self._restore)
        os.chdir(self.tmpdir)

    def _restore(self) -> None:
        os.chdir(self._cwd)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, rel: str, content: str) -> None:
        path = self.tmpdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(content, encoding="utf-8")

    def _write_skill(self, name: str, parent: str = "skills") -> None:
        self._write(f"{parent}/{name}/SKILL.md", VALID_BODY.format(name=name))

    def _run(self) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = validate_skills.main()
        return rc, out.getvalue(), err.getvalue()

    def test_valid_skill_passes(self) -> None:
        self._write_skill("foo")
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_no_skills_at_all_fails(self) -> None:
        # No skills/ and no .agents/skills/ — nothing to validate is an error,
        # not a silent pass.
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("no SKILL.md files found", err)

    def test_empty_skills_dir_fails(self) -> None:
        (self.tmpdir / "skills").mkdir()
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("no SKILL.md files found", err)

    def test_skills_dir_absent_but_agents_skills_present_passes(self) -> None:
        # A repo with only repo-local skills under .agents/skills/ (no
        # published skills/ tree) still validates.
        self._write_skill("foo", parent=".agents/skills")
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_agents_skills_name_mismatch_fails(self) -> None:
        # .agents/skills/<name>/SKILL.md is validated exactly like a
        # published skill — a name/directory mismatch still fails.
        self._write(".agents/skills/foo/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("does not match parent directory", err)

    def test_stray_outside_skills_fails(self) -> None:
        # Guard against a copy-pasted plugin tree silently passing validation.
        self._write_skill("foo")
        self._write_skill("bar", parent="plugins/other-plugin/skills")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("plugins/other-plugin/skills/bar/SKILL.md", err)
        self.assertIn("not at the documented path", err)

    def test_nested_subskill_fails(self) -> None:
        self._write("skills/foo/bar/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("nested sub-skills are not supported", err)

    def test_hidden_dirs_skipped(self) -> None:
        # .agents/skills/ is the one hidden root that IS validated; every
        # other dot-prefixed directory stays excluded.
        self._write_skill("foo")
        self._write_skill("bar", parent=".agents/skills")
        self._write(".github/SKILL.md", VALID_BODY.format(name="github"))
        self._write(".cache/plugins/x/skills/y/SKILL.md", VALID_BODY.format(name="y"))
        self._write(".claude/skills/z/SKILL.md", VALID_BODY.format(name="z"))
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 2", out)

    def test_missing_frontmatter(self) -> None:
        self._write("skills/foo/SKILL.md", "no frontmatter here\n")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("missing or malformed YAML frontmatter", err)

    def test_invalid_yaml(self) -> None:
        # Unterminated quoted string -> YAMLError.
        self._write(
            "skills/foo/SKILL.md",
            '---\nname: foo\ndescription: "unterminated\n---\n',
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("invalid YAML frontmatter", err)

    def test_frontmatter_not_a_mapping(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\n- just\n- a\n- list\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("must be a YAML mapping", err)

    def test_name_dir_mismatch(self) -> None:
        self._write("skills/foo/SKILL.md", VALID_BODY.format(name="bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("does not match parent directory", err)

    def test_invalid_kebab_case(self) -> None:
        self._write("skills/Foo_Bar/SKILL.md", VALID_BODY.format(name="Foo_Bar"))
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("not kebab-case", err)

    def test_missing_description(self) -> None:
        self._write("skills/foo/SKILL.md", "---\nname: foo\n---\n\nbody\n")
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("missing required key 'description'", err)

    def test_disallowed_keys(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nbogus: 1\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("disallowed frontmatter keys", err)
        self.assertIn("bogus", err)

    def test_mixed_frontmatter_keys_fail_without_crash(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nbogus: 1\ntrue: 2\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("disallowed frontmatter keys", err)
        self.assertIn("bogus", err)
        self.assertIn("True", err)

    def test_description_at_limit_passes(self) -> None:
        desc = "a" * validate_skills.DESCRIPTION_MAX_LEN
        self._write(
            "skills/foo/SKILL.md",
            f"---\nname: foo\ndescription: {desc}\n---\n",
        )
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_description_over_limit_fails(self) -> None:
        desc = "a" * (validate_skills.DESCRIPTION_MAX_LEN + 1)
        self._write(
            "skills/foo/SKILL.md",
            f"---\nname: foo\ndescription: {desc}\n---\n",
        )
        rc, _, err = self._run()
        self.assertEqual(rc, 1)
        self.assertIn("'description' is 1025 characters", err)
        self.assertIn("Codex limit", err)

    def test_allowed_optional_keys_pass(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nlicense: MIT\nallowed-tools: Read,Write\n---\n",
        )
        rc, out, _ = self._run()
        self.assertEqual(rc, 0)
        self.assertIn("validated 1", out)

    def test_model_and_effort_pass(self) -> None:
        self._write(
            "skills/foo/SKILL.md",
            "---\nname: foo\ndescription: x\nmodel: sonnet\neffort: medium\n---\n",
        )
        rc, out, err = self._run()
        self.assertEqual(rc, 0, err)
        self.assertIn("validated 1", out)


class AllowedKeysTest(unittest.TestCase):
    """Both frontmatter validators accept exactly the keys that the harness-layout matrix lists."""

    def _verdicts(self, key: str, value: str | None = "x") -> tuple[list[str], dict[str, str]]:
        """Return the CI errors and the status of each audit-facts check for one extra frontmatter line.

        The line is `key: value`, or the bare `key` text when `value` is None. A required key keeps its valid value.
        """
        fields = {"name": "foo", "description": "x"}
        extra = key if value is None else f"{key}: {fields.get(key, value)}"
        lines = [f"{name}: {fields[name]}" for name in fields if name != key] + [extra]
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "skills/foo"
            package.mkdir(parents=True)
            _ = (package / "SKILL.md").write_text("---\n" + "\n".join(lines) + "\n---\n", encoding="utf-8")
            errors = validate_skills.validate_frontmatter(package / "SKILL.md")
            checks = cast(list[dict[str, object]], audit_facts(package)["checks"])
            return errors, {str(c["id"]): str(c["status"]) for c in checks}

    @pytest.mark.ac("frontmatter-harness-neutral:AC-1")
    def test_both_validators_equal_the_matrix(self) -> None:
        self.assertEqual(set(validate_skills.ALLOWED_KEYS), matrix_keys())
        self.assertEqual(set(FACTS_KEYS), matrix_keys())

    @pytest.mark.ac("frontmatter-harness-neutral:AC-2")
    def test_every_matrix_key_passes_both_validators(self) -> None:
        for key in sorted(matrix_keys()):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key)
                self.assertEqual(errors, [])
                self.assertEqual((facts["frontmatter.known-keys"], facts["frontmatter.syntax"]), ("pass", "pass"))

    @pytest.mark.ac("frontmatter-harness-neutral:AC-3")
    def test_a_key_outside_the_matrix_fails_both_validators(self) -> None:
        for key in ("invented", "version"):
            with self.subTest(key=key):
                self.assertNotIn(key, matrix_keys())
                errors, facts = self._verdicts(key)
                self.assertEqual(len(errors), 1)
                self.assertTrue(errors[0].endswith(f"disallowed frontmatter keys: ['{key}']"), errors)
                self.assertEqual(facts["frontmatter.known-keys"], "fail")

    @pytest.mark.ac("frontmatter-harness-neutral:AC-7")
    def test_a_quoted_key_reads_as_its_bare_key_in_both_validators(self) -> None:
        for key in ('"version"', "'version'"):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key)
                self.assertEqual(len(errors), 1)
                self.assertIn("disallowed frontmatter keys: ['version']", errors[0])
                self.assertEqual(facts["frontmatter.known-keys"], "fail")
        for key in ('"hide"', "'hide'"):
            with self.subTest(key=key):
                # `true` makes the read key observable: a dropped key leaves the skill model-invoked.
                errors, facts = self._verdicts(key, "true")
                self.assertEqual(errors, [])
                self.assertEqual(facts["frontmatter.known-keys"], "pass")
                self.assertEqual(facts["user-only.canonical-flag"], "fail")

    @pytest.mark.ac("frontmatter-harness-neutral:AC-8")
    def test_a_line_that_is_not_a_supported_key_fails_both_validators(self) -> None:
        for key, value in (("foo.bar", "x"), ("123", "x"), ('"ver\\"sion"', "x"), ("'foo''bar'", "x"),
                           ("license:MIT", None), ("? version", None)):
            with self.subTest(key=key):
                errors, facts = self._verdicts(key, value)
                self.assertEqual(len(errors), 1)
                self.assertEqual(facts["frontmatter.syntax"], "fail")


BODY_SKILL = """---
name: {name}
description: a test skill
---

{body}
"""


class ValidateBodyTest(unittest.TestCase):
    """Cover the body-portability gate (validate_skills.validate_body).

    Curd 3 added validate_body() to flag Claude-only tool names and
    harness-coupled CLI fragments baked into a skill BODY as instruction
    logic — they silently no-op on Codex / opencode. The gate is scope-aware:
    a token is allowed only under an explicitly Claude-Code-scoped heading (or
    on a line carrying the same explicit label), and the `/plugin` matcher
    must not fire on documentation paths like `/plugin-dev` or
    `/reference/plugins/`. These tests lock that contract — without them a
    regression that drops the gate, broadens it to false-positive on doc
    paths, or loses the scope exemption would pass CI silently.
    """

    def _body_errors(self, body: str, name: str = "foo") -> list[str]:
        path = Path("skills") / name / "SKILL.md"
        with tempfile.TemporaryDirectory() as tmp:
            full = Path(tmp) / path
            full.parent.mkdir(parents=True, exist_ok=True)
            _ = full.write_text(BODY_SKILL.format(name=name, body=body), encoding="utf-8")
            return validate_skills.validate_body(full)

    def test_body_violation_fails(self) -> None:
        # Each Claude-coupled token in unscoped body logic must be flagged.
        cases = {
            "Ask via AskUserQuestion to confirm.": "AskUserQuestion",
            "Track steps with TodoWrite.": "TodoWrite",
            "Run claude mcp add context7 to wire it.": "claude mcp add",
            "Then run /plugin to install.": "/plugin",
        }
        for body, label in cases.items():
            with self.subTest(token=label):
                errors = self._body_errors(body)
                self.assertEqual(
                    len(errors), 1, f"{label!r} body should yield exactly one error, got {errors}"
                )
                self.assertIn("harness-neutral", errors[0])
                self.assertIn(label, errors[0])

    def test_per_harness_scoped_heading_passes(self) -> None:
        # A token under an explicitly Claude-Code-scoped heading is deliberate.
        body = (
            "Default portable instructions here.\n\n"
            "## Claude Code only\n\n"
            "Ask via AskUserQuestion and track with TodoWrite.\n"
        )
        self.assertEqual(self._body_errors(body), [])

    def test_per_harness_scoped_inline_passes(self) -> None:
        # The exemption also applies when the offending line itself carries the
        # explicit Claude-Code label, not only via a preceding heading.
        body = "On Claude Code, ask via AskUserQuestion; elsewhere ask in plain text.\n"
        self.assertEqual(self._body_errors(body), [])

    def test_inline_scope_lead_in_list_item_passes(self) -> None:
        # A bulleted per-harness clause is a legitimate lead-in too — the
        # leading "- " must not defeat the inline-scope exemption.
        body = "- On Claude Code, track steps with TodoWrite.\n"
        self.assertEqual(self._body_errors(body), [])

    def test_incidental_claude_code_substring_does_not_exempt(self) -> None:
        # The inline exemption is anchored to a scope LEAD-IN, not any
        # appearance of the substring "claude-code". A line that mentions
        # `claude-code` for an unrelated reason — here the Serena CONTEXT name,
        # exactly the serena-config:50 shape that motivated tightening this —
        # must NOT exempt a coupled token planted on the same line. Without the
        # anchor a future edit that drops AskUserQuestion onto such a line would
        # pass CI silently — the whitewash this gate exists to stop.
        body = (
            "Pick a Serena context (`claude-code`, `ide`); "
            "then ask via AskUserQuestion.\n"
        )
        errors = self._body_errors(body)
        self.assertEqual(len(errors), 1, f"incidental substring must not exempt, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_trailing_scope_mention_does_not_exempt(self) -> None:
        # Only a lead-in scopes the line. A scope label that appears AFTER the
        # coupled token is not a deliberate per-harness clause and must not
        # whitewash it.
        errors = self._body_errors("Use AskUserQuestion (Claude Code only).\n")
        self.assertEqual(len(errors), 1, f"trailing scope must not exempt, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_scope_resets_after_unscoped_heading(self) -> None:
        # A Claude-scoped section must NOT leak its exemption into the next,
        # unscoped section — otherwise one labelled heading whitewashes the
        # whole rest of the file.
        body = (
            "## Claude Code only\n\n"
            "Use AskUserQuestion here — fine.\n\n"
            "## General usage\n\n"
            "Use AskUserQuestion here too — should fail.\n"
        )
        errors = self._body_errors(body)
        self.assertEqual(len(errors), 1, f"expected one error from the unscoped section, got {errors}")
        self.assertIn("AskUserQuestion", errors[0])

    def test_token_in_unscoped_heading_fails(self) -> None:
        # A coupled token planted in an UNSCOPED heading is still body text and
        # must be flagged — the heading branch exempts only headings whose own
        # text scopes to Claude Code. Regression guard for the bypass where the
        # token scan was skipped on every heading line.
        for body in ("## Use AskUserQuestion to confirm\n", "## Install via /plugin\n"):
            with self.subTest(body=body):
                errors = self._body_errors(body)
                self.assertEqual(len(errors), 1, f"token in unscoped heading must fail, got {errors}")
                self.assertIn("harness-neutral", errors[0])

    def test_token_in_scoped_heading_passes(self) -> None:
        # The flip side: a coupled token in a heading whose own text scopes to
        # Claude Code is deliberate and must still pass.
        self.assertEqual(self._body_errors("## Claude Code only: AskUserQuestion\n"), [])

    def test_doc_paths_not_false_positive(self) -> None:
        # The `/plugin` matcher uses a negative lookahead so documentation
        # references do not trip the gate; only the bare command does.
        body = (
            "See the /plugin-dev skill and /reference/plugins/ docs.\n"
            "The /plugins marketplace lists everything.\n"
        )
        self.assertEqual(self._body_errors(body), [])

    def test_bare_plugin_command_fails(self) -> None:
        # Guard the other side of the lookahead: a bare /plugin command (here
        # followed by end-of-line) is a real Claude-Code coupling and must fail,
        # so the doc-path exclusion can't be widened into a blanket pass.
        errors = self._body_errors("Install it by running /plugin\n")
        self.assertEqual(len(errors), 1, f"bare /plugin should fail, got {errors}")
        self.assertIn("/plugin", errors[0])

    def test_clean_body_passes(self) -> None:
        body = "Ask via your harness's interactive-prompt mechanism; if none, ask in plain text.\n"
        self.assertEqual(self._body_errors(body), [])


if __name__ == "__main__":
    _ = unittest.main()
