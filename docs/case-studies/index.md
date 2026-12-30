# Case studies

specprism run on the published history of real APIs, on a directory of
over 4,100 of them, and on FastAPI projects' code against their committed
specs. The spec studies use default settings and no know-how. Each study
comes with a script under `bench/` that reproduces its numbers.

| API | spec | versions | result |
|---|---|---|---|
| [Stripe](stripe.md) | OpenAPI 3.0, one 4–5 MB JSON file | 11 monthly versions of 2026 | every documented breaking change flagged; breaking findings in "additive" monthly versions are real changes |
| [OpenAI](openai.md) | OpenAPI 3.1, one 5.5 MB JSON file, generated | 151 consecutive commits | silent on every "Clarify" commit; every removal on the wire flagged; 773 breaking findings in 0.4.1 down to 23 |
| [GitHub](github.md) | OpenAPI 3.0, one 14 MB JSON file per dated version | 61 consecutive commits inside one version | 3 breaking findings, all real slips; 0.6.0's 5 false alarms fixed |
| [specprism and oasdiff](oasdiff.md) | the GitHub, OpenAI and Stripe pairs above | 220 pairs, both tools with default settings | CI fails on 19 pairs with specprism, 59 with oasdiff; 30 against 10 on OpenAI with policies aligned |
| [APIs.guru](apisguru.md) | 1,970 OpenAPI 3 and 2,168 Swagger 2.0 specs from 701 providers | each spec against itself, 1,480 version pairs | every spec but one invalid YAML file, and every pair, goes through |
| [swagger2openapi](swagger2openapi.md) | 500 Swagger 2.0 specs from APIs.guru and their conversion by swagger2openapi | each spec against its conversion, default and `drop_ref_siblings` | no breaking finding on 464 specs (487 with `drop_ref_siblings`); each remaining one has a known cause |
| [FastAPI drift](fastapi-drift.md) | four FastAPI projects that commit their generated spec | the last 40 commits that touched each API | three in sync on every commit; one field missing from hachi's spec for 26 merges, while its guard's job was already red |
| [Hard cases](hard-cases.md) | six minimal pairs from other tools' issue trackers | false alarms and a missed break, pinned by tests | right on all six; the missed break, a warning before, now fails |
