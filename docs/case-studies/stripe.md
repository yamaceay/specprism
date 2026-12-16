# Case study: Stripe's API history

Stripe publishes its OpenAPI spec in
[github.com/stripe/openapi](https://github.com/stripe/openapi): one 4–5 MB
JSON file, a new version every month. It makes a good test because Stripe
promises that **monthly versions only add things** and that breaking changes
wait for a new release name (`clover` → `dahlia` → `endive`), and it
[lists those breaking changes](https://docs.stripe.com/changelog). So:

- a breaking finding in a monthly version is either a false alarm or a real
  slip worth a look;
- a new release name shows whether specprism catches what Stripe itself calls
  breaking.

We ran `specprism check` on each pair of consecutive versions from February
to December 2026, with default settings and no know-how.

## Results

| versions | breaking | warning | info | breaking in 0.3.0 |
|---|---:|---:|---:|---:|
| 2026-02-25.clover → **2026-03-25.dahlia** | 13 | 23 | 340 | 34 |
| 2026-03-25 → 2026-04-22 | 2 | 42 | 257 | 12 |
| 2026-04-22 → 2026-05-27 | 7 | 13 | 331 | 13 |
| 2026-05-27 → 2026-06-24 | 6 | 8 | 156 | 7 |
| 2026-06-24 → 2026-07-29 | 3 | 20 | 238 | 13 |
| 2026-07-29 → 2026-08-26 | 1 | 13 | 252 | 7 |
| 2026-08-26.dahlia → **2026-09-30.endive** | 69 | 136 | 879 | 66 |
| 2026-09-30 → 2026-10-28 | 0 | 83 | 968 | 9 |
| 2026-10-28 → 2026-11-18 | 0 | 29 | 297 | 11 |
| 2026-11-18 → 2026-12-16 | 0 | 2,406 | 748 | 11 |

Each check takes about 3 seconds and under 300 MB. In the eight monthly
versions, breaking findings dropped from 83 in 0.3.0 to 19, and **all 19 are
fields removed**, e.g. `card.iin` and most request parameters of
`POST /v1/terminal/refunds`.

Most of the 64 that disappeared were false alarms. Stripe often moves a field
to an identical copy of its schema, renames the `title` of a union member, or
writes out a default (`additionalProperties: true`). specprism now compares a
re-pointed ref by what the two schemas contain (and reports their differences
where the ref is used), pairs renamed union members by content, and drops
stated defaults. Ten more are now warnings: responses that gained a union
member, such as 9 terminal reader responses that may now return a deleted
reader (`terminal.reader` → `deleted_terminal.reader | terminal.reader`). A
new member in a response is judged like a new enum value there (see
[OpenAI](openai.md#reading-a-commit) for the rule that makes it fail).

## The `endive` release

Of the breaking changes Stripe lists for 2026-09-30.endive that show in the
spec, specprism flags every one as breaking: the billing cycle anchor that
became an object, `configurations` removed from Account Links v2,
`countries` → `country` in Financial Connections, `payment_method_types`
removed from Checkout, PaymentIntents and SetupIntents, `score` no longer required in
Payment Evaluation, the PayTo fields, and `paypay` removed from the payment
method types clients may send. From the report:

```markdown
- ❌ **removed** ×6 `…/request/content/application~1x-www-form-urlencoded/schema/properties/payment_method_types`
  - `api:endpoints/POST ~1v1~1checkout~1sessions/request/…/properties/payment_method_types`
  - `api:endpoints/POST ~1v1~1payment_intents/request/…/properties/payment_method_types`
  - … and 4 more
- ❌ **removed** `api:endpoints/POST ~1v1~1financial_connections~1sessions/request/…/properties/filters/properties/countries`
- ❌ **modified** `api:endpoints/POST ~1v1~1subscriptions~1{subscription_exposed_id}/request/…/properties/billing_cycle_anchor` · type: `string` → `object`
- ❌ **removed** ×29 `…/properties/igic`
- ❌ **removed** ×4 `…/properties/configurations`
- ❌ **modified** `api:schemas/insights_resources_payment_evaluation_signal_v2/properties/score` · required: `true` → `null`
```

Stripe also counts new values in response enums as breaking (new rejection
codes, for example). specprism rates those **warning** by default; one
policy rule makes them fail the check:

```yaml
rules:
  - when: {attr: enum, delta: added, context: {"@used_in": [output]}}
    severity: breaking
```

## A big month: 2026-12-16

In December Stripe wrote explicit limits onto existing parameters: `limit`
1..100, `month` 1..12, minimums on amounts and quantities. That is about
2,400 warnings, because a limit that appears where there was none may or may
not be new on the server. A limit that was already stated and is narrowed
counts as breaking. The Markdown report groups repeated findings, so the
month reads in a few lines:

```markdown
✅ **specprism: no unexplained blocking changes**

**warning**

- ❌ **modified** ×759 · minimum: `null` → `1`
- ❌ **modified** ×97 · maximum: `null` → `100`
- ❌ **modified** ×225 `…/additionalProperties` · maxLength: `null` → `500`
  …
- ❌ **added** ×8 `…/responses/200/content/application~1json/schema/anyOf/deleted_terminal.reader` · (type: terminal.reader → deleted_terminal.reader | terminal.reader)
```

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
bench/stripe.sh                  # or: bench/stripe.sh <workdir> <number of versions>
```

The script clones Stripe's repository (history only, no checkout), compares
the latest versions pairwise, prints the table above and writes each pair's
JSON and Markdown report.
