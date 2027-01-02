# skillz-measure-command: a measure-only mode of /skillz

Source: spec skillz-measure-command (durable spec corpus, created 2027-01-02)

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN an author reads the mode table in `SKILL.md` or `README.md` THE SYSTEM SHALL show a `measure <path>` row and an unchanged `autoimprove <path>` row with its alias `experiment`. |  |
| AC-2 | test | WHEN an author reads the `SKILL.md` frontmatter THE SYSTEM SHALL list `measure` in the description, the trigger phrases and the `argument-hint`. |  |
| AC-3 | test | WHEN an author types `/skillz measure <path>` THE SYSTEM SHALL direct the agent to steps 1 to 3 of the run guide, which measure once and write `report.json` without an edit to the skill. The tests check the guide text; only a live run proves that the agent follows it. |  |
| AC-4 | test | WHEN an author asks `measure` to compare an edit with the previous version THE SYSTEM SHALL direct the agent to the existing offline comparison of two reviewed baselines on the same cases. The tests check the guide text; only a live run proves that the agent follows it. |  |
| AC-5 | test | WHEN a file under `skills/skillz/`, `README.md` or `docs/research/skillz-eval-model.md` tells an author to use a `/skillz` mode THE SYSTEM SHALL name only a mode or alias of the mode table, and the lines that send an author to measure SHALL name `measure`. The test SHALL NOT depend on backticks alone. |  |
| AC-6 | test | WHEN an author has a finished `measure` baseline and does not ask for search THE SYSTEM SHALL tell the agent to stop after the report, and WHEN the author asks for search THE SYSTEM SHALL require the reviewed baseline and a separate budget approval. The tests check the guide text; only a live run proves that the agent follows it. |  |
| AC-7 | process | WHEN the docs tests run (`test_skill_docs.py`, `test_seed.py`, `test_autoimprove_claims.py`, and the mode-fixture tests) THE SYSTEM SHALL pass, and the new mode-table and mode-word tests SHALL fail on `main` at 7e547b25. | The pull request body: the failing run on 7e547b25 and the passing run on the branch. |
