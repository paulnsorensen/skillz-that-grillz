# Improve a skill or agent

## Mode: improve

**Specific request.** Read the target and the relevant tests. Skip the audit, session analysis and steps 1–3.
No `need` run is required. Resolve unclear choices with the user. Do not add unrelated fixes.
For advice only, do not edit or run anything. For existing results, start at step 2 of [Compare one cut](#compare-one-cut).
A report or a PR body is not approval.

- Record the starting body size (bytes after frontmatter divided by four, approximately).
- For a prompt shortcut, follow [Compare one cut](#compare-one-cut) instead of the remaining bullets.
- For fixed work, use the Offload steps Find and Contract. Include the cost and delivery plan.
  Get explicit approval for dependency writes.
- Show the exact change and get approval before writing, unless the user already approved it.
  If the user declines, stop. Follow § Evals first in `SKILL.md` before editing instructions.
- Apply only the approved change. For an offload, follow Implement, Deliver and Wire.
  For new or changed helpers, follow § Verify helpers with pytest in Offload.
  Continue at step 4.

**General request.** Start at step 1. Use this path for the improve pass in `add`.

1. Get a current audit of the target.
   Reuse an audit report from this conversation when its target and content id match. Name the reused report.
   An `unavailable` content id never matches.
   Otherwise run `audit` steps 1-3. When Usage is absent, state why.
2. Show the findings table before the first edit, with one recommendation per finding.
   Recommend `apply` for a `<certain>` finding of severity medium or higher that does not change protocol semantics.
   Use Find before you recommend an offload.
   Recommend `offload` or `decline` for a Deterministic offload finding. An offload changes protocol semantics, so it needs explicit approval.
   Recommend `apply` or `decline` for every other finding. Give the reason.
   For each offload, give the cost comparison and delivery plan. Request approval for dependency writes in step 3.
3. Ask the user one approval question that covers every surfaced finding.
   Before a behavior or protocol change, the parent writes or confirms its eval (§ Evals first).
   Apply the approved findings. Follow the Offload steps for each approved offload.
   Record the declined findings as residuals.
   A delegated run returns the findings to its parent, and the parent asks.
   A PR body or a report is not approval.
   For an approved edit to an existing helper, follow § Verify helpers with pytest in Offload.
4. Keep the target's voice and protocol semantics. Change them only for an approved item.
5. Run the prose check on the target file and each changed reference before you report completion.
6. Re-measure the body. Report before/after tokens and the residual findings.
   For a direct edit, name the change instead of audit findings. Mark Usage and audit as skipped.
   Run the repo's quality gate. Report any failure and stop before deployment.
   After a behavior fix, offer to check named cases.
   Get case and call approval before running them. Without a live check, report the behavior as unverified.
7. For distributed targets, get separate approval to deploy the exact version. During `add`, leave deployment to step 9.
   If approved, run the repo's deploy step. Confirm the copy matches source.
   A same-name vendored skill overwrites a local one.

Done means: the report names the direct edit, the reused audit or the fresh audit.
For an audit, the user saw every finding before the first edit and approved or declined each one.
The run applies only approved changes. Each behavior change follows § Evals first.
The body is ≤5k tok. The inspector reports an empty `long_sentences` list. The repo's quality gate exits 0.

## Compare one cut

A prompt shortcut replaces a repeated request with a short command. Start with plain instructions.
Keep the inputs, defaults, output, error handling, safety checks and approval boundaries.
Prefer an existing command for fixed rules. Otherwise prefer `fromargs` to validate shorthand or apply defaults.
Never infer consent from arguments or defaults.
Packaging with `wedge` is optional. Treat a helper or packaging change as a separate edit, never part of a cut.

1. If the user declines spending, stop. Report that the cut remains unverified.
   Ask for the full prompt and the equivalent command with arguments. Check what must not change.
   Propose one contiguous deletion of whole instruction lines from the body of `SKILL.md`. Show the diff and get approval to test it.
   Keep the last verified version intact. Follow § Evals first and stage only the shorter file outside the target.
2. Check that the approved cases cover the behavior and safeguards at risk. Never use a `need` result as the baseline.
   Compare the current version and the cut on identical tasks, inputs, graders, harness, model, effort and repeats.
   Never reuse `need` approval, calls or scores. Do not use this comparison to authorize search or promotion.
   For advice on existing results, check both versions and these settings. Then go to step 4.
3. For new evidence, confirm the origin of the cases and the safeguards with the author.
   Never use reserved cases, pad a small set, run search or deploy.
   - For a new skill with exactly three original, reviewed task cases, follow “Compare one instruction cut” from `SKILL.md`.
     Confirm that the author never reserved any of them. Keep the cut outside the target and the fresh private output directory.
     Use `run --compare-cut` for one combined preview. Show the tasks, graders and total call estimate.
     Keep `comparison.json` private. Its task and judge counts alone cannot prove whole-run savings.
   - For other eligible sets, follow the `autoimprove` run guide for reviewed development measurements only.
     Apply the cut to a private copy. Preview each version in a fresh private directory. Show both estimates and the total.

   Ask once for approval for the cases and the combined call limit before spending. Get separate trust for commands and probes.
   Respect each preview's limits. If the runner refuses the comparison or the user declines, stop. Do not switch methods.
   Missing evidence means unverified.
4. Compare each task and matching attempt. If any task gets worse, keep the last verified version.
   Reject even one lost pass or broken safeguard. A gain elsewhere cannot offset a loss.
   Keep the original if the evidence is incomplete or inconclusive, the budget runs out or the target changes.
   Do not apply an unverified cut.
5. Report typing and run tokens separately:
   - **Typing per use:** full prompt characters minus command characters, including arguments.
     An unchanged command saves no additional typing after a body cut.
   - **Run tokens:** compare complete task runs before and after, including tool calls and results.
     Report unknown savings for incomplete counts. Keep body estimates and evaluation costs separate.
6. Recommend the shortest verified version on these cases. For advice only, stop here.
   Get approval before applying the exact diff. Recheck the original, the approved cases and the safeguards first.
   Return to step 4 of `improve` after applying it. Never start another cut without a request.

**Another cut:** Start from the verified cut the author accepted and applied. Keep the original reviewed tasks and grading.
Measure both versions again with fresh output, a new preview and fresh case and budget approval.
Never reuse a measurement receipt or spending approval.
