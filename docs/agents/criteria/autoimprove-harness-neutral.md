# autoimprove-harness-neutral: each adapter declares its capabilities, and every stop message and doc table derives from them

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the runner asks what an adapter can do THE SYSTEM SHALL read one declared `Capabilities` value per adapter class, and `supporting` SHALL list the adapters whose declared feature is true |  |
| AC-2 | test | WHEN a journey case meets a task role that cannot hold a conversation THE SYSTEM SHALL stop with `journey-unsupported` and name every adapter that declares conversation |  |
| AC-3 | test | WHEN a capture kind, a run-level role option, a role-file option, or a contract surface part meets an adapter without that capability, through `run` or a direct `Harness.evaluate` THE SYSTEM SHALL name the adapters that the capability data computes, and a changed declaration SHALL change the named adapters |  |
| AC-4 | test | WHEN a source file under `packages/skillz/src` holds a stop fix THE SYSTEM SHALL NOT hard-code `run with --harness claude`, `apply only to --harness claude`, or `apply only to a claude role` |  |
| AC-5 | test | WHEN `experiment-harness.md` shows the adapter capability table THE SYSTEM SHALL match the table that the declared capabilities render |  |
| AC-6 | test | WHEN `autoimprove-run.md` shows a `run` example THE SYSTEM SHALL select the harness through `"${HARNESS[@]}"` and hard-code no `--harness` value |  |
| AC-7 | test | WHEN `scaffold` writes a draft contract, or a run has no contract, THE SYSTEM SHALL use the one shared plain-language invocation that names no host syntax such as `/NAME` or `$NAME` |  |
| AC-8 | process | WHEN the recipes name a harness fact THE SYSTEM SHALL carry the check date and mark each fact without a primary source as unverified | review of `skills/skillz/references/harness-recipes.md` in this change |
| AC-9 | test | WHEN `run`, `need`, `doctor`, or `self-test --preflight-only` gets no `--harness` and no role file, or a role in the role file has no `adapter`, THE SYSTEM SHALL stop with `harness-required` before any harness work and list the supported harnesses from the code; a finished run SHALL still show its report |  |
| AC-10 | test | WHEN the runner sizes the preflight of a role identity THE SYSTEM SHALL count the roles that the Claude adapter class serves, not the roles whose adapter declares capture |  |
| AC-11 | test | WHEN the runner records the harness options THE SYSTEM SHALL use the key `harness_options` in the run record and in the compatibility fingerprint for every adapter, and a run record of the earlier schema SHALL stop with `run-schema-old` and stay unchanged |  |
