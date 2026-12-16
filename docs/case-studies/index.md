# Case studies

specprism run on the published history of real APIs, with default settings
and no know-how. Each study comes with a script under `bench/` that
reproduces its numbers.

| API | spec | versions | result |
|---|---|---|---|
| [Stripe](stripe.md) | OpenAPI 3.0, one 4–5 MB JSON file | 11 monthly versions of 2026 | every documented breaking change flagged; breaking findings in "additive" monthly versions are real changes |
| [OpenAI](openai.md) | OpenAPI 3.1, one 5.5 MB JSON file, generated | 151 consecutive commits | silent on every "Clarify" commit; every removal on the wire flagged; 773 breaking findings in 0.4.1 down to 23 |
