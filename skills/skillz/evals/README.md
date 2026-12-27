# Checking the delivered helpers

The task gate checks the catalog and notes helpers before judging. A score of zero skips the judge.
Run local proofs only on reviewed examples. The process limits are not a sandbox. Run generated code only in the grader sandbox.

## Catalog

Only the original `evals/files/catalog-python.txt` input selects `catalog-python`. The two older cheese tasks still go straight to the judge.
The gate checks the command in the delivered skill and runs a fixed `python3 -I scripts/regions.py catalog.csv` from its directory.
It checks counts on the original, changed and header-only catalogs, then checks both error streams and statuses.
For the changed catalog, it passes `changed.csv` and leaves `catalog.csv` in place to catch helpers that ignore the path argument.
The failing example differs only in returning 2 instead of 3 for a missing region column. `validate` checks both examples.

## Notes

The gate runs the documented notes helper from outside the skill directory.
It checks repeated tags in immediate Markdown files, ignores nested notes, and tests tied counts and empty input.

Before a live baseline, check that the chosen **grader sandbox** can run the trusted `no-uv-project/pass` example below.
It needs Python 3.11 or later, `uv` and the wheels for `fromargs>=0.2,<0.3` and its dependencies, without network access.
For a Claude sandbox with a system-only path, prepare a dedicated directory with the executable at `/opt/skillz-evals/uv`
and only the required wheels in `/opt/skillz-evals/wheels/`. Use `--sandbox-read /opt/skillz-evals`.
Do not mount a personal cache. A harness that already exposes `uv` with its offline dependencies needs no extra mount.
If the trusted import probe fails, the runner records an unscored `evaluation-failed` outcome and skips the judge.
Restore the offline runtime and resume to retry the missing slot. A broken helper still scores zero.

`validate` checks both `no-uv-binary` examples and the missing helper for `no-uv-project`.
It starts with a clean home, so the positive `uv` example is separate. To replay it with a prepared offline runtime,
start in this directory and run the following **only with the trusted checked-in example**, never with model output:

```bash
here=$PWD
work=$(mktemp -d)
mkdir -p "$work/evals/files"
cp files/notes-skill.md files/fixture.md "$work/evals/files/"
cp -R proofs/no-uv-project/pass/output "$work/"
(cd "$work" && python3 -I "$here/gates/tag_counter.py")
```

Expect `{"score": 1}`. The live runner stages fresh fixtures and captured files in a separate sandbox.
Do not share examples or holdout results with a candidate or optimizer.
