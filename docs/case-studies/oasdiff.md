# Case study: specprism and oasdiff

[oasdiff](https://github.com/oasdiff/oasdiff) is the established open-source
tool for breaking changes in OpenAPI specs. We ran `oasdiff breaking`
(1.46.0) and `specprism check` (0.8.0) on the same pairs as the other case
studies, both with default settings, and read every kind of disagreement by
hand.

The two tools count differently: oasdiff reports a change once for every
endpoint it reaches, and specprism once where it is made. So the table
compares the **verdict per pair**: would a CI gate fail? For specprism that
is an unexplained breaking finding, for oasdiff an error.

## Results

| | pairs | specprism fails | oasdiff fails | oasdiff, additions in responses as warnings |
|---|---:|---:|---:|---:|
| [GitHub](github.md), inside one dated version | 60 | **2** | 12 | 2 |
| [OpenAI](openai.md), consecutive commits | 150 | **11** | 35 | 28 |
| [Stripe](stripe.md), monthly versions | 10 | 7 | 10 | 8 |

The two tools agree on 15 pairs that fail and 158 that pass. Each tool takes
a few seconds per pair (oasdiff: median 1.3 s; specprism: 2–3 s).

## Where only oasdiff fails (42 pairs)

**A policy difference: additions in responses.** A new enum value or a new
`oneOf` / `anyOf` member in a response is an error for oasdiff and a warning
for specprism, because a typed client may meet a value it doesn't know, but
nothing it sends stops working. All 10 GitHub pairs are this kind. Both
tools can be set either way: in specprism with one policy rule (see the
[Stripe case study](stripe.md#the-endive-release)), in oasdiff with a
severity file. With these demoted, oasdiff fails on the same 2 GitHub pairs
as specprism.

**Rewrites that don't change the contract.** This is the difference that
remains with policies aligned, and it is largest on OpenAI's spec, which a
tool generates. Each of these was checked against the spec text:

- `enum: [x]` rewritten as `const: x`: more than 2,000 oasdiff errors over
  the 150 OpenAI pairs, two per occurrence ("const value added" and "enum
  value removed"). One commit says it in its message: *Replace enum arrays
  with const for fixed string values in schema*.
- a `oneOf` with one member unwrapped: `anyOf: [oneOf: [X], null]` became
  `anyOf: [X, null]` ("removed subschema #1").
- a union member whose `title` was renamed, with the same content
  (Stripe's `invoice_payment_method_options_param` →
  `subscription_payment_method_options_param`).
- `not: {type: [array, string, number, boolean]}` rewritten as
  `type: [object, null]`, the same set of values ("type changed").
- `null` moved from an enum into its own `anyOf` branch ("widened by adding
  null"; it was allowed before).
- an `if` / `else` that makes `images` required *unless*
  `previous_request_id` is given: the request got looser, and oasdiff
  reports the new `if` and `else` as errors.

**Fields added to responses.** oasdiff also rates a new optional or required
field in a response as an error in several OpenAI pairs. Clients receive one
more field; nothing they send changes.

**One change described differently.** When a Stripe endpoint started to
return `anyOf: [terminal.reader, deleted_terminal.reader]`, oasdiff reported
three "required property removed" errors (`id`, `label`, `device_type`).
No property was removed: the response gained a second possible shape, which
is what specprism reports (*added `…/schema/anyOf/deleted_terminal.reader`*,
a warning).

We found no breaking change that only oasdiff caught.

## Where only specprism fails (5 OpenAI pairs)

- **Three removals that oasdiff rates lower:** a query parameter
  (`fleet_id`), request fields, and the response field
  `ProjectRateLimit.sources`. oasdiff rates the first two as warnings; the
  last appears only in `oasdiff changelog`, as info. Each commit says
  "Remove …". specprism treats anything that disappears from the wire as
  breaking.
- **Two false alarms in specprism.** A field's type narrowed from `number`
  to `integer`, and a new required field, both in Live-session event
  schemas. No API operation refers to these schemas, so specprism can't tell
  whether clients send or receive them, and stays on the safe side. Clients
  receive them, so both changes are safe. oasdiff only follows operations
  and ignores these schemas. From the next release, a `usage` rule in the
  OpenAPI source says how such schemas are used
  (`match: "api:schemas/LiveSession*"`, `used_in: [output]`; see the
  [Tutorial](../tutorial.md#9-policy)), and both false alarms go away.

## What it means

With default settings, specprism fails CI on 20 of 220 pairs and oasdiff on
57. Most of the gap is the default for additions in responses, which either
tool can change. What is left comes from specs that are rewritten without
changing what they mean, as generated specs often are: on OpenAI's, with
policies aligned, 11 commits fail with specprism and 28 with oasdiff. On a
hand-written spec like GitHub's, the two tools agree once their policies
match.

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
bench/github.sh ~/sp-bench/github        # or bench/openai.sh, bench/stripe.sh
bench/oasdiff.sh ~/sp-bench/github       # oasdiff on the same pairs
```

`bench/oasdiff.sh` takes the work directory a benchmark left behind, runs
`oasdiff breaking` on each pair, prints both verdicts side by side and keeps
oasdiff's JSON reports next to specprism's. It isn't part of CI: see
[Contributing](../contributing.md#benchmarks-on-real-apis).
