# Checking delivered helpers

The task gate runs the delivered helper in the grader sandbox before model judgment.
A failed check scores zero and skips the judge. Other tasks go straight to the judge.

- **Catalog:** Only the task with `evals/files/catalog.csv` as input requires the Python helper.
  The gate checks the command in the edited skill and runs the helper from the skill directory.
  It checks the counts on the original, changed and header-only files. It also checks both streams
  and the exit status: 0 for success, 2 for no argument and 3 for a missing region column.
  The task needs Python 3.11 or later, not `uv`. The separate `declined-fromargs` case still permits a shell pipeline.
- **Notes:** The gate runs the command from outside the skill directory. It checks repeated tags in
  immediate Markdown files, ignores nested notes, and tests tied counts and empty input.

Both notes cases have Python 3.11 or later without `uv`. One permits a bundled runtime. The other requires the standard library.
The notes gate runs with site packages disabled and no tools on PATH. It needs no extra mounts or package cache.
The task must deliver its own runtime when the case requires one.
The runner carries an exact copy of a frozen `scripts/*.pyz` into the grader, not into the judge prompt.
A missing or changed runtime, a second archive or an unreadable output path fails the delivery. The grader never fills in a missing archive.
Do not select `no-uv-project` for `need`. The run without the skill has no runtime to ship, so it always scores zero.

Replay both paths offline with `test_skillz_tag_counter.py` and the catalog with `test_skillz_catalog.py` before a live baseline.
The live runner stages fresh fixtures and captured files in a separate sandbox.
Do not share holdout results with a candidate or optimizer.

Only a live run tests the skill's instructions. Do not write fake transcripts.
Move fixed work into `scripts/` (see [fromargs](../references/fromargs.md)) and test that code offline.
