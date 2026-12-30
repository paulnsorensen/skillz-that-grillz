# skillz-eval-set-review: the user answers the design forks, then approves the whole eval set from one page

Source: skillz-eval-set-review (Paul Sorensen's request of 2026-12-27; decision ADR-062 in `docs/agents/decisions/skillz-autoimprove.md`)

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN `review` runs on a skill with eval files THE SYSTEM SHALL write one HTML file with no script and no external resource, and SHALL show for each family the request, the good answer, the wrong answer to catch, the code checks, and the judge checks |  |
| AC-2 | test | WHEN `evals/design.json` holds choices THE SYSTEM SHALL list the choices of the user apart from the choices of the agent |  |
| AC-3 | test | WHEN the user approves the hash of the page THE SYSTEM SHALL record that hash in `evals/design.json`, and the page, the report, and the record SHALL name the same hash; the page SHALL NOT say that the set is approved when the record fails |  |
| AC-4 | test | WHEN a case, a fixture, a gate, a module beside a gate, a script that a grader command names by absolute path, a rubric, a wrong answer, or a choice changes after the approval THE SYSTEM SHALL report `changed`, SHALL refuse the old hash with `cases-unapproved`, and SHALL record nothing; a hash with a typo SHALL NOT change the state that the page shows |  |
| AC-5 | test | WHEN `run` stops with `cases-unapproved` THE SYSTEM SHALL name a page of the draft cases that shows the hash which `--approve-cases` takes, and SHALL refuse the old hash after a change to the draft, to a choice, or to a wrong answer |  |
| AC-6 | test | WHEN a case or a contract kind declares `checks` THE SYSTEM SHALL show each one under the code checks |  |
| AC-7 | test | WHEN a skill has 38 journeys THE SYSTEM SHALL show one full case for each family, SHALL fold the other cases, and SHALL show the rules of a gate once; the shipped Skillz set SHALL have a wrong answer for each family |  |
| AC-8 | test | WHEN a case holds HTML text THE SYSTEM SHALL show it as text |  |
| AC-9 | test | WHEN the design file is invalid or names a family that has no case, the skill has no cases, or the output path is inside the skill THE SYSTEM SHALL stop with a coded error |  |
| AC-10 | test | WHEN a skill has no contract and no design file THE SYSTEM SHALL still build the page and SHALL show each missing wrong answer as a gap |  |
| AC-11 | test | WHEN Skillz designs an eval set in `add`, `improve`, `wedge`, or `autoimprove` THE instructions SHALL ask each fork alone before its cases, SHALL skip the questions when there are no forks, SHALL return the forks of a delegated run to its parent, and SHALL ask for one approval of the whole set |  |
| AC-12 | process | WHEN an agent follows these instructions in a live run THE agent SHALL ask the forks and wait for the approval | not verified: the journey `eval-set-review-todo-sort` covers it, and no live run has used it yet |
| AC-13 | test | WHEN a run leaves a draft case out of its score THE page SHALL say so in place of the checks of that case, and SHALL name the split of each family |  |
| AC-14 | test | THE page SHALL show for each case the grader that a run gives it, or the graders that a run can pick, and SHALL show each field of `expected` that a grader reads |  |
| AC-15 | test | THE SYSTEM SHALL ask for no sign-off on a single case: a draft with a `human_review` field SHALL stop as invalid, and `plan --multi-pass` SHALL give a review hash for judged cases without one |  |
| AC-16 | test | WHEN `run --case` takes some cases of a draft THE SYSTEM SHALL accept the design file of the whole draft, and the page and the hash SHALL hold only the wrong answers of the named cases |  |
