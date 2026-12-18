# Self-Optimizing Multi-Agent Systems for Deep Research

Arthur Câmara, Vincent Slot and Jakub Zavrel's research paper, verified 2026-12-14, shows how to revise one agent's prompt at a time while measuring the report produced by four agents.[^1]
Canonical source: [Self-Optimizing Multi-Agent Systems for Deep Research](https://arxiv.org/html/2604.02988v1)

## Four roles, one report

The deep research system divides work among an orchestrator, a reader, an aggregator and a writer.
In the authors' implementation of GEPA, an iteration selects a candidate system and a role to change.
Feedback about that role informs a replacement prompt.
The other roles stay in place, so the proposed change has to work with the rest of the system.[^1]

The researchers score the finished report against the question's rubric.
This design does not require adding four component scores or guessing how much each agent mattered.

## Minimal versus expert starting prompts

The ScholarQA-CS experiment used 29 training questions, 30 development questions and 50 test questions.
The paper reports these mean scores on the test questions:[^1]

| Starting prompts | Unchanged | Default GEPA | GEPA with task-specific feedback instructions |
| --- | ---: | ---: | ---: |
| Minimal | 0.513 | 0.685 | 0.705 |
| Expert | 0.667 | 0.670 | 0.701 |

Starting with expert prompts left a much smaller observed improvement under the default method.
The custom instructions also changed the result. Neither difference guarantees an improvement on another task.

## Limits for skill chains

The deep research experiment fixes the workflow, covers one subject and uses GPT-4.1-mini for several roles including grading.
The authors implemented the optimizer themselves.[^1]
This is evidence for changing one role and checking the whole task.
It does not compare the skillz runner with another optimizer or test changing which skill takes over.

[^1]: [Câmara, Slot and Zavrel, methods, Table 1 and limitations](https://arxiv.org/html/2604.02988v1)

_Source: https://arxiv.org/html/2604.02988v1 · Updated: 2026-12-14_
