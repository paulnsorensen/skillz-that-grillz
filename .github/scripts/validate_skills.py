#!/usr/bin/env python3
"""Validate every SKILL.md in the repository.

Per-file checks:
- Lives at exactly skills/<name>/SKILL.md (published) or
  .agents/skills/<name>/SKILL.md (repo-local) — no other scope, no nested
  sub-skills.
- Begins with a YAML frontmatter block (--- ... ---). CRLF and missing
  trailing newline are tolerated.
- Frontmatter parses as a YAML mapping.
- Required keys present and non-empty: name, description.
- Only spec fields and the host extensions of the harness-layout matrix are present.
- name is kebab-case, 1-64 chars, no leading/trailing/consecutive hyphens.
- name matches the parent directory name.
- description is at most 1024 characters (Codex enforces this limit).
- Body carries no host-specific tool name or CLI fragment (HOST_TOKENS) outside
  a section or line scoped to a host that owns it — skill bodies are portable.

Host scope grammar (case-insensitive; <Host> is a HOST_LABELS label):
- A scope phrase is an optional "On ", "For ", or "In ", then <Host>, then an
  optional "only" (space or hyphen), then an optional qualifier: "fallback",
  "notes", "setup", or "variant". Bold (`**`/`__`) may wrap the phrase.
- A heading scopes its section when its text is a scope phrase alone, or a
  scope phrase followed by ":", "(", " - ", " — ", or " – " and more text.
  Examples: "## Codex only", "### Zed", "## For Codex", "## Codex: update_plan".
- A line scopes itself when it opens with a scope phrase followed by "," or
  ":". Leading list markers (`-`, `*`, `+`, `1.`, `1)`) and blockquote markers
  (`>`) are skipped first. Examples: "On Codex, ...", "- Gemini CLI: ...",
  "1. **Codex**: ...", "Pi-only, ...".
- Any other mention of a host scopes nothing: "## Fallback when Codex is
  unavailable" and "Codex is not required." do not scope.
- A section ends at the next heading of the same or a shallower level,
  setext and empty headings included. A deeper heading that names no host keeps
  the parent scope.
- A heading inside a blockquote or a list item scopes only that container.
  The outer scope returns when the container ends.
- Block structure comes from a CommonMark parser (markdown-it-py). Fenced and
  indented code changes no scope, and a code line uses only the section scope.
  Every line, code included, is checked for host tokens.

Exit 0 on success, 1 on any failure.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import cast

import yaml
# markdown-it-py comes into the locked root environment through fromargs, cyclopts,
# and rich. A direct pin changes uv.lock, and the wedge example lock keys on it.
from markdown_it import MarkdownIt

# Spec fields plus the host extensions of the frontmatter matrix in
# skills/skillz/references/harness-layout.md. Tests pin this set and the
# audit-facts ALLOWED_KEYS (packages/skillz/src/skillz_experiments/_facts.py)
# to that matrix, so both validators accept the same keys.
ALLOWED_KEYS = {
    # Agent Skills spec
    "name",
    "description",
    "license",
    "compatibility",
    "metadata",
    "allowed-tools",
    # Claude Code, Cursor, OMP, OpenCode, Pi, Zed
    "disable-model-invocation",
    # Claude Code
    "disallowed-tools",
    "user-invocable",
    "argument-hint",
    "arguments",
    "when_to_use",
    "model",
    "effort",
    "context",
    "agent",
    "background",
    "hooks",
    "shell",
    # Claude Code, Cursor
    "paths",
    # OMP
    "hide",
    "enabled",
    "globs",
    "alwaysApply",
    # Cursor
    "icon",
    "color",
}

NAME_RE = re.compile(r"^(?!-)(?!.*--)[a-z0-9-]{1,64}(?<!-)$")
FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\s*(\r?\n|\Z)", re.DOTALL)
DESCRIPTION_MAX_LEN = 1024

# Host scope labels, used by the scope grammar in the module docstring. A label
# must be unambiguous: a bare "Claude", "Gemini", or "Pi" names a model, a
# number, or a board, not a host, so those labels need the product name
# ("Claude Code", "Gemini CLI", "Pi coding agent") or an "-only" suffix.
HOST_LABELS = {
    "Antigravity": r"antigravity(?:[ -]cli)?",
    "Claude Code": r"claude[ -](?:code|only)",
    "Codex": r"codex",
    "Copilot CLI": r"copilot[ -](?:cli|only)|github[ -]copilot(?:[ -]cli)?",
    "Gemini CLI": r"gemini[ -](?:cli|only)",
    "OMP": r"omp|oh-my-pi",
    "Pi": r"pi[ -](?:coding[ -]agent|only)",
    "Zed": r"zed",
}

# One TypeScript return type: a name with optional `.` qualification, generics,
# and `[]`, or a `|` union of such names. The `task(` token uses it to tell a
# typed method head (`task(): Promise<void> {`) from a call that a `:` follows.
TYPE_NAME = r"[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)*(?:<[^{}\n]*>)?(?:\[\])*"
RETURN_TYPE = rf"{TYPE_NAME}(?:\s*\|\s*{TYPE_NAME})*"
# Host-specific tool names and CLI fragments that break portability when baked
# into a skill BODY as instruction logic: another host has no such tool, so the
# instruction silently no-ops there. Each entry is (pattern, label, owning hosts).
# A token is allowed only where the section or line scopes to one of its owners.
# No host is the default. Only names unique to the listed hosts belong here; a
# generic word (`task`, `bash`, `question`, `shell`) would flag plain prose.
# A name without a primary source stays out of the table.
# Sources (checked 2026-11-30): code.claude.com/docs/en/tools-reference;
# github.com/openai/codex codex-rs/core/src/tools/handlers (multi_agents_spec.rs,
# request_user_input_async.rs at fd7f1f03); zed.dev/docs/ai/tools;
# github.com/google-gemini/gemini-cli packages/core/src/tools/tool-names.ts,
# definitions/base-declarations.ts, and docs/cli/skills.md (at 60f8082b);
# antigravity.google/docs/skills.md, docs/cli/reference.md, docs/subagents, and
# docs/sdk/tools; the GitHub Copilot CLI command reference; and the oh-my-pi and
# pi-mono skill docs.
#   - `/plugin`: the negative lookahead keeps documentation paths like
#     `/reference/plugins/` and `/plugin-dev` from matching — only the bare
#     command does.
#   - `task(`: only a bare call matches, indented calls included. A member,
#     path, or decorator call (`self.task()`, `$q->task()`, `Q::task()`,
#     `@app.task()`), a declaration (`def task(`, `fn task(`, `func task(`,
#     `fun task(`, `function task(`, with any spaces or tabs after the keyword),
#     a method declaration (`task() {`, `async task(item) {`, `task(): void {`),
#     and the prose `task(s)` do not. The method declaration rule also passes
#     any call whose `)` and a `{` block follow on the same line (`if task(x) {`,
#     a trailing lambda); a host tool call takes no block. A `:` after the `)`
#     passes only as one RETURN_TYPE before a `{` that ends the line or closes at
#     once (`{}`), so a ternary `task(x) : {` and the prose `task(x): pass {` are
#     calls. A `.`, `->`, or `@` before a whitespace run does not exempt a call:
#     `1. task(`, a sentence end, and the prose arrow `-> task(` are bare calls.
#     A lookbehind has a fixed width, so the pattern consumes the whole
#     whitespace run before `task` and checks the keyword in front of that run.
HOST_TOKENS = [
    (r"\bAskUserQuestion\b", "AskUserQuestion (Claude Code tool)", ("Claude Code",)),
    (r"\bTodoWrite\b", "TodoWrite (Claude Code tool)", ("Claude Code",)),
    (r"\bTask(?:Create|Get|List|Update)\b", "TaskCreate/TaskUpdate (Claude Code tools)", ("Claude Code",)),
    (r"\b(?:Enter|Exit)PlanMode\b", "EnterPlanMode/ExitPlanMode (Claude Code tools)", ("Claude Code",)),
    (r"claude\s+mcp\s+add", "`claude mcp add` (Claude Code CLI)", ("Claude Code",)),
    (r"/plugin(?![\w/-])", "`/plugin` (Claude Code and Antigravity CLI slash command)",
     ("Claude Code", "Antigravity")),
    (r"\bspawn_agent\b", "spawn_agent (Codex and Zed tool)", ("Codex", "Zed")),
    (r"\bwait_agent\b", "wait_agent (Codex tool)", ("Codex",)),
    (r"\bupdate_plan\b", "update_plan (Codex tool)", ("Codex",)),
    (r"\brequest_user_input(?:_async)?\b", "request_user_input (Codex tool)", ("Codex",)),
    (r"(?:^|[^\w.@$\s](?<!->)(?<!::)|(?<!\bdef)(?<!\bfn)(?<!\bfun)(?<!\bfunc)(?<!\bfunction)(?<!\s)\s+)"
     + r"task\((?!s\))(?![^()\n]*\)\s*(?:\{|:\s*" + RETURN_TYPE + r"\s*\{\s*(?:\}\s*[;,]?\s*)?$))",
     "`task(...)` (OMP and Copilot CLI tool)", ("OMP", "Copilot CLI")),
    (r"/skill:", "`/skill:<name>` (Pi and OMP command)", ("Pi", "OMP")),
    (r"\bask_user\b", "ask_user (Copilot CLI and Gemini CLI tool)", ("Copilot CLI", "Gemini CLI")),
    (r"\b(?:read|write|stop|list)_bash\b", "read_bash/write_bash (Copilot CLI tools)", ("Copilot CLI",)),
    (r"\bcopilot\s+(?:mcp|plugin)\b", "`copilot mcp`/`copilot plugin` (Copilot CLI)", ("Copilot CLI",)),
    (r"\bwrite_todos\b", "write_todos (Gemini CLI tool)", ("Gemini CLI",)),
    (r"\brun_shell_command\b", "run_shell_command (Gemini CLI tool)", ("Gemini CLI",)),
    (r"\bactivate_skill\b", "activate_skill (Gemini CLI tool)", ("Gemini CLI",)),
    (r"\b(?:enter|exit)_plan_mode\b", "enter_plan_mode/exit_plan_mode (Gemini CLI tools)", ("Gemini CLI",)),
    (r"\binvoke_agent\b", "invoke_agent (Gemini CLI tool)", ("Gemini CLI",)),
    (r"\btracker_(?:(?:create|update|get)_task|list_tasks)\b", "tracker_*_task (Gemini CLI tools)",
     ("Gemini CLI",)),
    (r"gemini\s+(?:extensions\s+install|skills\b)", "`gemini extensions install`/`gemini skills` (Gemini CLI)",
     ("Gemini CLI",)),
    (r"\binvoke_subagent\b", "invoke_subagent (Antigravity tool)", ("Antigravity",)),
    (r"\bask_question\b", "ask_question (Antigravity tool)", ("Antigravity",)),
    (r"\bagy\s+plugin\b", "`agy plugin` (Antigravity CLI)", ("Antigravity",)),
]


def _scope_phrase(label: str) -> str:
    """Return the scope phrase of the module docstring grammar for one label."""
    return (
        rf"(?:\*\*|__)?(?:(?:on|for|in)\s+)?(?:{label})(?:[ -]only)?"
        rf"(?:\s+(?:fallback|notes|setup|variant))?(?:\*\*|__)?"
    )


HOST_SCOPE_HEADING = {
    host: re.compile(rf"(?i)^{_scope_phrase(label)}(?:$|\s*[:(]|\s+[-—–]\s)")
    for host, label in HOST_LABELS.items()
}

# The per-LINE exemption is anchored to a lead-in phrase: the scope phrase must
# OPEN the line, after list and blockquote markers, and end in "," or ":". The
# anchor matters: without it a bare `claude-code` substring appearing for an
# UNRELATED reason — e.g. the Serena context NAME `claude-code` in a config
# table — would silently exempt that line from the body gate, the exact
# whitewash class this gate exists to stop.
LINE_MARKERS = r"^[ \t]*(?:(?:>[ \t]*)|(?:[-*+]|\d{1,9}[.)])[ \t]+)*"
HOST_SCOPE_LINE = {
    host: re.compile(rf"(?i){LINE_MARKERS}{_scope_phrase(label)}\s*[,:]")
    for host, label in HOST_LABELS.items()
}
HOST_PATTERNS = [(re.compile(pattern), label, hosts) for pattern, label, hosts in HOST_TOKENS]
MARKDOWN = MarkdownIt("commonmark")
NEWLINE_RE = re.compile(r"\r\n?|\n")
CONTAINER_OPEN = ("blockquote_open", "list_item_open")
CONTAINER_CLOSE = ("blockquote_close", "list_item_close")

# A container is the (first line, end line) span of a blockquote or a list item.
Container = tuple[int, int]
Sections = list[tuple[int, set[str]]]


def validate_path_shape(path: Path) -> str | None:
    parts = path.parts
    is_published = len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md"
    is_repo_local = (
        len(parts) == 4
        and parts[0] == ".agents"
        and parts[1] == "skills"
        and parts[3] == "SKILL.md"
    )
    if not is_published and not is_repo_local:
        return (
            f"{path}: file is not at the documented path skills/<name>/SKILL.md "
            f"or .agents/skills/<name>/SKILL.md (nested sub-skills are not supported)"
        )
    return None


def _under_hidden_dir(path: Path) -> bool:
    """True when a hidden directory component hides `path` from discovery.

    `.agents/skills/` is the one hidden root that carries real, validated
    skills (repo-local tooling); every other dot-prefixed directory (`.github`,
    `.cache`, a `plugins/.../skills` copy, ...) stays excluded.
    """
    parts = path.parts
    for i, part in enumerate(parts[:-1]):
        if part == ".agents" and i + 1 < len(parts) - 1 and parts[i + 1] == "skills":
            return False
        if part.startswith("."):
            return True
    return False


def validate_frontmatter(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    if not match:
        return [f"{path}: missing or malformed YAML frontmatter (expected leading --- ... ---)"]

    try:
        fm = cast(object, yaml.safe_load(match.group(1)))
    except yaml.YAMLError as exc:
        return [f"{path}: invalid YAML frontmatter: {exc}"]

    if not isinstance(fm, dict):
        return [f"{path}: frontmatter must be a YAML mapping"]

    mapping = cast(dict[object, object], fm)
    errors: list[str] = []
    name = mapping.get("name")
    description = mapping.get("description")

    if not name:
        errors.append(f"{path}: missing required key 'name'")
    elif not isinstance(name, str):
        errors.append(f"{path}: 'name' must be a string")
    else:
        if not NAME_RE.match(name):
            errors.append(
                f"{path}: name '{name}' is not kebab-case (1-64 chars, lowercase a-z 0-9, no leading/trailing/consecutive hyphens)"
            )
        if name != path.parent.name:
            errors.append(
                f"{path}: name '{name}' does not match parent directory '{path.parent.name}'"
            )

    if not description:
        errors.append(f"{path}: missing required key 'description'")
    elif not isinstance(description, str) or not description.strip():
        errors.append(f"{path}: 'description' must be a non-empty string")
    elif len(description) > DESCRIPTION_MAX_LEN:
        errors.append(
            f"{path}: 'description' is {len(description)} characters; max is {DESCRIPTION_MAX_LEN} (Codex limit)"
        )

    extra = set(mapping) - ALLOWED_KEYS
    if extra:
        errors.append(f"{path}: disallowed frontmatter keys: {sorted(extra, key=str)}")

    return errors


def heading_scope(text: str) -> set[str]:
    """Return the hosts that a heading's inline text scopes its section to."""
    return {host for host, pattern in HOST_SCOPE_HEADING.items() if pattern.match(text.strip())}


def line_scope(line: str) -> set[str]:
    """Return the hosts that a prose line's lead-in scopes that line to."""
    return {host for host, pattern in HOST_SCOPE_LINE.items() if pattern.match(line)}


def _block_structure(body: str) -> tuple[dict[int, tuple[int, str, Container | None]], set[int]]:
    """Map each heading's first line to (level, text, container), and collect code lines.

    The CommonMark parser owns block structure: fences (also inside list items
    and blockquotes), indented code, and ATX, empty, and setext headings. The
    container of a heading is its innermost blockquote or list item, or None.
    Line numbers are 0-based and count lines as NEWLINE_RE splits the body.
    """
    headings: dict[int, tuple[int, str, Container | None]] = {}
    code: set[int] = set()
    containers: list[Container] = []
    tokens = MARKDOWN.parse(body)
    for index, token in enumerate(tokens):
        if token.type in CONTAINER_CLOSE:
            _ = containers.pop()
        if token.map is None:
            continue
        start, end = token.map
        if token.type in CONTAINER_OPEN:
            containers.append((start, end))
        elif token.type in ("fence", "code_block"):
            code.update(range(start, end))
        elif token.type == "heading_open":
            container = containers[-1] if containers else None
            headings[start] = (int(token.tag[1]), tokens[index + 1].content, container)
    return headings, code


def _enter_heading(sections: Sections, level: int, text: str) -> None:
    """Update the heading stack for one heading.

    A heading ends every open section at its level or deeper. A heading that
    names no host inherits the scope of its parent section.
    """
    while sections and sections[-1][0] >= level:
        _ = sections.pop()
    own = heading_scope(text)
    sections.append((level, own or (sections[-1][1] if sections else set())))


def validate_body(path: Path) -> list[str]:
    """Reject host-specific tools and CLI fragments in the body.

    A skill body is portable instruction text consumed by every harness.
    Naming one host's tool or CLI there silently breaks on the others. Such a
    token is allowed only inside a section whose heading scopes to a host that
    owns it, or on a prose line whose lead-in scopes to such a host. The module
    docstring states the scope grammar. A line lead-in replaces the section
    scope for that line. A code line uses only the section scope. A heading
    inside a container changes the section stack only until the container ends.
    """
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    body = text[match.end():] if match else text
    headings, code = _block_structure(body)

    errors: list[str] = []
    sections: Sections = []
    # Each frame keeps the section stack from before a container's first heading.
    frames: list[tuple[Container, Sections]] = []
    for number, line in enumerate(NEWLINE_RE.split(body)):
        while frames and frames[-1][0][1] <= number:
            sections = frames.pop()[1]
        if number in headings:
            level, heading, container = headings[number]
            if container is not None and not (frames and frames[-1][0] == container):
                frames.append((container, list(sections)))
            # A heading is body text too: its own scope covers it, and a token in
            # an unscoped heading (e.g. "## Use AskUserQuestion") is flagged.
            _enter_heading(sections, level, heading)
        section: set[str] = sections[-1][1] if sections else set()
        scoped = section if number in code or number in headings else line_scope(line) or section
        for pattern, label, hosts in HOST_PATTERNS:
            if pattern.search(line) and not scoped.intersection(hosts):
                errors.append(
                    f"{path}: body uses {label} outside a section or line scoped to {' or '.join(hosts)}"
                    + " — skill bodies must be harness-neutral"
                )
    return errors


def validate(path: Path) -> list[str]:
    shape_error = validate_path_shape(path)
    if shape_error:
        return [shape_error]
    return validate_frontmatter(path) + validate_body(path)


def main() -> int:
    skill_files = sorted(
        p for p in Path(".").rglob("SKILL.md")
        if not _under_hidden_dir(p)
    )
    if not skill_files:
        print(
            "ERROR: no SKILL.md files found under skills/ or .agents/skills/",
            file=sys.stderr,
        )
        return 1

    all_errors: list[str] = []
    for sf in skill_files:
        all_errors.extend(validate(sf))

    if all_errors:
        for e in all_errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(
            f"\nFAIL: {len(all_errors)} error(s) across {len(skill_files)} SKILL.md file(s)",
            file=sys.stderr,
        )
        return 1

    print(f"OK: validated {len(skill_files)} SKILL.md file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
