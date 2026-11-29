# autoimprove-harness-neutral: each adapter declares its capabilities, and every stop message and doc table derives from them

Source: reconstructed from the harness-neutrality audit of 2026-11-29

| id | kind | criterion | verified by |
| --- | --- | --- | --- |
| AC-1 | test | WHEN the runner asks what an adapter can do THE SYSTEM SHALL read one declared `Capabilities` value per adapter class, and `supporting` SHALL list the adapters whose declared feature is true |  |
| AC-2 | test | WHEN a journey case meets a task role that cannot hold a conversation THE SYSTEM SHALL stop with `journey-unsupported` and name every adapter that declares conversation |  |
| AC-3 | test | WHEN a capture kind, a run-level Claude option, or a contract surface part meets an adapter without that capability THE SYSTEM SHALL name the adapters that the capability data computes |  |
| AC-4 | test | WHEN a source file under `packages/skillz/src` holds a stop fix THE SYSTEM SHALL NOT hard-code `run with --harness claude` |  |
| AC-5 | test | WHEN `experiment-harness.md` shows the adapter capability table THE SYSTEM SHALL match the table that the declared capabilities render |  |
| AC-6 | test | WHEN `autoimprove-run.md` shows a `run` example THE SYSTEM SHALL select the harness through `"${HARNESS[@]}"` and hard-code no `--harness` value |  |
| AC-7 | test | WHEN `scaffold` writes a draft contract THE SYSTEM SHALL write a plain-language invocation that names no host syntax such as `/NAME` or `$NAME` |  |
| AC-8 | process | WHEN the recipes name a harness fact THE SYSTEM SHALL carry the 2026-11-29 check date and mark each fact without a primary source as unverified | review of `skills/skillz/references/harness-recipes.md` in this change |
| AC-9 | process | WHEN `--harness` or a role-file `adapter` is absent THE SYSTEM SHALL keep its published default, and the harness reference SHALL state both defaults and why they stay | review of `skills/skillz/references/experiment-harness.md` in this change |
