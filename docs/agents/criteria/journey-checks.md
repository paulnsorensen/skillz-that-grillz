# journey-checks: a journey declares rules that code decides before the judge

Source: ADR-057 in `docs/agents/decisions/skillz-autoimprove.md`

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN a journey kind of the contract or a journey case gives `checks` THE SYSTEM SHALL accept a list of named checks, each with exactly one of `changed`, `file`, `reply`, `ran`, `skill`, and `before`; a bad list SHALL stop with `contract-checks-invalid` or `journey-checks-invalid` and name the kind or the case, the check, and the problem; another grader or another case kind SHALL take no `checks` |  |
| AC-2 | test | WHEN a journey finishes THE SYSTEM SHALL decide the checks of the kind and then the checks of the case, before the gate command and the judge, and record each name with its verdict in `checks`; one failed check SHALL score the case 0 with `gate-failed` and call no gate command and no judge; a kind with `checks` SHALL need no gate command and no sandbox for one |  |
| AC-3 | test | WHEN one flow runs on Claude and on Codex THE SYSTEM SHALL give each check the same verdict |  |
| AC-4 | test | WHEN the run does not prove the answer of a check, because the snapshot lacks the text of a file, the order of two steps or the result of a step is not known, or a regex search does not finish, THE SYSTEM SHALL record `null` and not fail the case; WHEN the run has no step THE SYSTEM SHALL fail every check |  |
| AC-5 | test | WHEN a case has a check and the task adapter shows no steps THE SYSTEM SHALL stop with `journey-checks-unsupported` before the first model call |  |
| AC-6 | test | WHEN a check fails THE SYSTEM SHALL name it with redacted evidence in a `gate_diagnostic` of at most 1000 characters, and show it in the search feedback and in the export |  |
| AC-7 | test | WHEN a check changes THE SYSTEM SHALL change the contract identity or the case hash, and show each case check in the approval question; a draft that drops or changes a check of `journeys.json` SHALL stop with `cases-uncovered`; a contract with no `checks` SHALL keep its data and identity |  |
| AC-8 | test | WHEN an author file holds `checks` THE SYSTEM SHALL accept or refuse it the same way in the generated schema and in the Python reader |  |
| AC-9 | process | WHEN the docs change THE SYSTEM SHALL describe each kind of check, its options, the `null` verdict, and when a rule needs a criterion or a gate file | review of `eval-formats.md` and `experiments.md` |
| AC-10 | test | WHEN a contract has checks and no gate command THE SYSTEM SHALL run the whole flow from the source and from the built archive: the seed that breaks a check scores 0 with no judge call, and the edit that satisfies it is promoted |  |
| AC-11 | test | WHEN a check names a command THE SYSTEM SHALL find it in each documented form of a shell line, and SHALL NOT count a quoted argument, a comment, a redirect target, or the text of a here-document as a command |  |
| AC-12 | test | WHEN a run leaves a hidden file THE SYSTEM SHALL give its text to each check whose glob has a hidden part, and to no other check; WHEN the runner, Git, Python, or the sandbox makes a file THE SYSTEM SHALL NOT count it as a change |  |
