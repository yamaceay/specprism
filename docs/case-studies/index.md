# Case studies

specprism run on the published history of real APIs, with default settings
and no know-how. Each study comes with a script under `bench/` that
reproduces its numbers.

| API | spec | versions | result |
|---|---|---|---|
| [Stripe](stripe.md) | OpenAPI 3.0, one 4–5 MB JSON file | 11 monthly versions of 2026 | every documented breaking change flagged; breaking findings in "additive" monthly versions are real changes |
