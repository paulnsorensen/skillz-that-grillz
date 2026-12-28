# codex-effort: a Codex role takes a reasoning effort

Source: the "Done means" list of the request of 2026-12-27, after easy-cheese PR 1009

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN `run --harness codex --effort LEVEL` or a Codex role of a role file gives an effort THE SYSTEM SHALL accept it |  |
| AC-2 | test | WHEN a Codex role has an effort THE SYSTEM SHALL pass `-c model_reasoning_effort="LEVEL"` to `codex exec` and `codex app-server` and keep `--ignore-user-config` on `codex exec`; WHEN it has none THE SYSTEM SHALL pass the same arguments as before |  |
| AC-3 | test | WHEN the adapter does not know an effort, or the model catalog of the installed Codex does not list it for the model, THE SYSTEM SHALL stop before any model call, also of a Claude role, and name the accepted values |  |
| AC-4 | test | WHEN a role has an effort THE SYSTEM SHALL show it in `harness.ROLE.effort` of `run.json` and the report; WHEN two runs differ only in the effort of a role THE SYSTEM SHALL give them different role fingerprints and compatibility fingerprints, and a resume with another `--effort` SHALL stop with `run-config-differs` |  |
| AC-5 | test | WHEN a Codex run gets `--sandbox-read` or `--sandbox-seconds` THE SYSTEM SHALL refuse it and name the adapters that take it |  |
| AC-6 | process | WHEN the adapter runs the installed Codex with an effort THE SYSTEM SHALL complete a real call | one live `Codex.invoke` and one live journey turn at `high`, recorded in the PR |
