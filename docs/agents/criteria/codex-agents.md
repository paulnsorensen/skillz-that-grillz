# codex-agents: a Codex journey runs sub-agents when the contract declares `Agent`

Source: the easy-cheese Cook evaluation on `gpt-6-sol`, whose journeys stopped with "changed the journey thread"

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the contract `surface` declares the `Agent` tool THE SYSTEM SHALL let the Codex task role start sub-agents; the reflection role, the judge role, and a task role without the declaration SHALL have `agents.enabled=false` and `features.multi_agent=false` |  |
| AC-2 | test | WHEN a known thread starts a sub-agent THE SYSTEM SHALL accept the events of its thread, also those that arrive before the announcement; a thread that no known thread announces, or any other thread without the declaration, SHALL stop the journey |  |
| AC-3 | test | WHEN the root turn ends while a sub-agent, also a nested one, runs or is about to run THE SYSTEM SHALL keep the journey turn open until every agent is idle |  |
| AC-4 | test | WHEN a journey turn ends THE SYSTEM SHALL charge the tokens of every agent of the turn without the forked history, and report no usage when a finished agent turn has no count |  |
| AC-5 | test | WHEN a step comes from a sub-agent THE SYSTEM SHALL label it with the agent path, keep it out of the replies, and tell the judge what the label means; a trace without such a step SHALL give the judge the same instruction as before |  |
| AC-6 | test | WHEN a Codex case that is not a journey runs with a declared `Agent` THE SYSTEM SHALL stop with `contract-surface-unsupported` before a model call |  |
| AC-7 | test | WHEN the installed Codex runs a journey with a sub-agent THE SYSTEM SHALL keep the sub-agent in the sandbox, keep its files, and count its tokens |  |
