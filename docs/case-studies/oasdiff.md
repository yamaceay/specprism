# Case study: specprism and oasdiff

[oasdiff](https://github.com/oasdiff/oasdiff) is the established open-source
tool for breaking changes in OpenAPI specs. We ran `oasdiff breaking`
(1.46.0) and `specprism check` (0.13.0) on the pairs of the other case
studies, both with default settings, and read every kind of disagreement by
hand. The first run used specprism 0.8.0; see
[Rerun on 0.13.0](#rerun-on-0130) for what changed.

The two tools count differently: oasdiff reports a change once for every
endpoint it reaches, and specprism once where it is made. So the table
compares the **verdict per pair**: would a CI gate fail? For specprism that
is an unexplained breaking finding, for oasdiff an error.

## Results

| | pairs | specprism fails | oasdiff fails | oasdiff, additions in responses as warnings |
|---|---:|---:|---:|---:|
| [GitHub](github.md), inside one dated version | 60 | **2** | 12 | 2 |
| [OpenAI](openai.md), consecutive commits | 150 | **10** | 37 | 30 |
| [Stripe](stripe.md), monthly versions | 10 | 7 | 10 | 8 |

The two tools agree on 14 pairs that fail and 156 that pass. Each tool takes
a few seconds per pair (median: oasdiff 1.4 s, specprism 2 s).

## Where only oasdiff fails (45 pairs)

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
  and ignores these schemas. Since 0.9.0, a `usage` rule in the
  OpenAPI source says how such schemas are used
  (`match: "api:schemas/LiveSession*"`, `used_in: [output]`; see the
  [Tutorial](../tutorial.md#9-policy)), and both false alarms go away.

## What it means

With default settings, specprism fails CI on 19 of 220 pairs and oasdiff on
59. Most of the gap is the default for additions in responses, which either
tool can change. What is left comes from specs that are rewritten without
changing what they mean, as generated specs often are: on OpenAI's, with
policies aligned, 10 commits fail with specprism and 30 with oasdiff. On a
hand-written spec like GitHub's, the two tools agree once their policies
match.

## Rerun on 0.13.0

On 2026-12-30 we reran both tools with oasdiff unchanged (1.46.0 is still
its latest release) and specprism 0.13.0, each benchmark pinned to the last
commit of its window with `UNTIL`:

| | window | pinned at | specprism | oasdiff | aligned |
|---|---|---|---:|---:|---:|
| GitHub | 61 commits to 2026-12-21 | `60dbd8d9` | 2 → 2 | 12 → 12 | 2 → 2 |
| OpenAI | 151 commits, 2026-11-13 to 2026-12-23 | `b7b41b8` | 11 → 10 | 35 → 37 | 28 → 30 |
| Stripe | 11 versions to 2026-12-16 | `900f92c` | 7 → 7 | 10 → 10 | 8 → 8 |

GitHub and Stripe give the first run's numbers exactly. OpenAI does not, and
the reason is the pairs, not either tool: the first run did not record its
window, and on the window above specprism 0.8.0 fails on the same 10 pairs
as 0.13.0. No window of 151 commits that holds every OpenAI pair the first
run named gives the first run's 11 and 35, so we report the pinned window's
numbers. Every kind of disagreement described above still occurs, and the
pairs where only specprism fails are the same five.

The OpenAI window is later than the one in the [OpenAI case study](openai.md)
(2026-10-30 to 2026-12-16): this comparison ran a week after it, on the
latest commits then.

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
UNTIL=60dbd8d9 bench/github.sh ~/sp-bench/github     # OpenAI: b7b41b8, Stripe: 900f92c
bench/oasdiff.sh ~/sp-bench/github                    # oasdiff on the same pairs
```

We ran oasdiff in its Docker image, `tufin/oasdiff:v1.46.0`
(`sha256:67581554d27e2ea46d16723da327be473d4d5480541f57dabb91fee8a7ae06cf`),
through a wrapper set as `OASDIFF`. `bench/oasdiff.sh` takes the work directory a benchmark left behind, runs
`oasdiff breaking` on each pair, prints both verdicts side by side and keeps
oasdiff's JSON reports next to specprism's. It isn't part of CI: see
[Contributing](../contributing.md#benchmarks-on-real-apis).
