# Build skills

Build skills is OpenAI's Codex documentation page for skills, last verified on 2026-11-29. Its browser title is "Build skills | ChatGPT Learn".
It supports two skillz facts: Codex invokes a skill with a `$name` mention, and Codex reads `.agents/skills`.
Canonical source: [Build skills](https://learn.chatgpt.com/docs/build-skills)

## Skill invocation in Codex

Codex invokes a skill explicitly when the user types `$` and the skill name, or runs `/skills`, in the Codex CLI or the IDE extension.
The page documents no `/skill-name` form.
A prompt that starts with `/name` or with `$name` is therefore host syntax, not a neutral invocation.

## Skill discovery in Codex

Codex reads `.agents/skills` in each directory from the working directory up to the repository root.
It also reads `$HOME/.agents/skills`, `/etc/codex/skills`, and bundled system skills. It follows a symlinked skill folder.
A user-only skill needs `agents/openai.yaml` with `policy.allow_implicit_invocation: false`, because Codex ignores `disable-model-invocation`.

## Limits of this page

The page does not list `$CODEX_HOME/skills` or the project `.codex/skills`. The loader source does; see [Codex 0.154 skill discovery and isolation](./codex-skill-discovery-isolation.md).
Codex documentation URLs on `developers.openai.com` redirect to `learn.chatgpt.com`.
The invocation sentence came through a summarizing fetch, not a byte-exact quote.
Topic page: [Agent skill host facts](../research/agent-skill-host-facts.md).

_Source: https://learn.chatgpt.com/docs/build-skills · Updated: 2026-11-30_
