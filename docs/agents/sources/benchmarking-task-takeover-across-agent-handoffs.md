# Benchmarking Task Takeover Across Agent Handoffs

Wenyuan Li and colleagues' HSC-Bench research paper, verified 2026-12-14, tests what a receiving agent can do when the conversation before the handoff stays fixed.[^1]
Canonical source: [Benchmarking Task Takeover Across Agent Handoffs](https://borowiecki.dev/pdf/2610.36523)

## Isolating the receiver

HSC-Bench fixes the source agent's history and the point where the next agent takes over.
It varies the information available to the receiver while keeping the task and scoring criteria stable.
The reference state used for evaluation is distinct from the information the receiver normally sees.[^1]

For example, the receiver may need to report a completed address change without performing it again.
The report and the record of actions answer different questions.
A correct report alone would miss a repeated operation.[^1]

## Screening for shortcuts

The authors tested whether a task could be solved from just the final request, user messages or output format.
They also checked whether richer history or a reference state made it attainable.
They retained 739 of 1,130 synthetic candidates after screening.
A separate collection contains 300 tasks about recovering repository evidence.[^1]

Screening can require model calls. The counts are not evidence that all those checks can run offline.

## What a fixed history cannot test

A fixed handoff tests one receiver with particular inputs.
It cannot show how often a live sender produces those inputs.
The study covers a single transfer, not a sequence of handoffs.[^1]
A fresh end-to-end trial is still needed for a claim about the complete chain.

[^1]: [Li et al., Handoff State Continuity Benchmark, task construction and limitations](https://borowiecki.dev/pdf/2610.36523)

_Source: https://borowiecki.dev/pdf/2610.36523 · Updated: 2026-12-14_
