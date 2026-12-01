# skillz-test-files-uncounted: test files of a skill do not count against the package limit

Source: user request of 2026-11-30 (generate-design-doc run stopped with a bare package size ValueError)

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN a skill file is a test file and not a declared surface file THE SYSTEM SHALL keep it as frozen bytes in the sandbox copy, leave it out of the 1,000,000-character package count, and never offer it as an editable component |  |
| AC-2 | test | WHEN the runner classifies a skill file THE SYSTEM SHALL call `*.test.*`, `*.spec.*`, `test_*.py`, `*_test.py`, and a file below `tests/` or `__tests__/` a test file, and no other file |  |
| AC-3 | test | WHEN the counted text exceeds the package limit THE SYSTEM SHALL stop with `package-too-large` and give the total, the limit, and the largest counted files |  |
| AC-4 | test | WHEN a fresh run meets a package over the limit THE SYSTEM SHALL stop before the `cases-unapproved` stop |  |
| AC-6 | test | WHEN a test file leaves the package count THE SYSTEM SHALL still hold it to the 24 MiB per-file and 64 MiB total frozen limits with `frozen-file-too-large` |  |
| AC-7 | test | WHEN a declared agent, MCP config, or companion guide is on a test path THE SYSTEM SHALL keep it as counted, read-only text. The scripts that the MCP config runs stay read-only. |  |
| AC-8 | test | WHEN a small UTF-8 test contains a fixture name, runner term, or harness token THE SYSTEM SHALL treat it as seed vocabulary without making the test editable |  |
| AC-5 | process | WHEN this change merges THE SYSTEM SHALL pass `just build` | `just build` exits 0 |
