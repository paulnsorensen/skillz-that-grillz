# skill-helper-tests-ci: run offline helper tests with pytest

Source: spec skill-helper-tests-ci

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | process | WHEN an offload or an edit to an existing helper is approved THE SYSTEM SHALL save tests with that skill, run the real helper offline and report results separately from live evals | Live wedge and improve transcripts and file changes, including the reported prerequisites and command |
| AC-2 | process | WHEN setup stops before approval or the change has no helper THE SYSTEM SHALL leave helper tests untouched | Compare files before and after the approval stop and a no-helper run |
| AC-3 | test | WHEN a second skill adds a test with the same filename THE SYSTEM SHALL collect both with the same printed pytest command, without importing Skillz |  |
| AC-4 | test | WHEN a helper returns incorrect output THE SYSTEM SHALL fail the command and identify the skill by test path |  |
| AC-5 | process | WHEN a prerequisite is missing, the helper cannot run offline or intended tests do not run THE SYSTEM SHALL name the blocker and remedy without claiming verification | Live setup with missing pytest or an uncached dependency, and a skipped or empty run |
