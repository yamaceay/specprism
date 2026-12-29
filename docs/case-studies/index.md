# Case studies

specprism run on the published history of real APIs, and on a directory of
nearly 2,000 of them, with default settings and no know-how. Each study
comes with a script under `bench/` that reproduces its numbers.

| API | spec | versions | result |
|---|---|---|---|
| [Stripe](stripe.md) | OpenAPI 3.0, one 4–5 MB JSON file | 11 monthly versions of 2026 | every documented breaking change flagged; breaking findings in "additive" monthly versions are real changes |
| [OpenAI](openai.md) | OpenAPI 3.1, one 5.5 MB JSON file, generated | 151 consecutive commits | silent on every "Clarify" commit; every removal on the wire flagged; 773 breaking findings in 0.4.1 down to 23 |
| [GitHub](github.md) | OpenAPI 3.0, one 14 MB JSON file per dated version | 61 consecutive commits inside one version | 3 breaking findings, all real slips; 0.6.0's 5 false alarms fixed |
| [specprism and oasdiff](oasdiff.md) | the GitHub, OpenAI and Stripe pairs above | 220 pairs, both tools with default settings | CI fails on 20 pairs with specprism, 57 with oasdiff; 28 against 11 on OpenAI with policies aligned |
| [APIs.guru](apisguru.md) | 1,970 OpenAPI 3 specs from 701 providers | each spec against itself, 295 version pairs | 99.8% of specs and 100% of pairs go through, up from 98.8% and 99.7% |
| [Hard cases](hard-cases.md) | six minimal pairs from other tools' issue trackers | false alarms and a missed break, pinned by tests | right on all six; the missed break, a warning before, now fails |
