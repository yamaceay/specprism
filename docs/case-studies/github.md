# Case study: GitHub's API history

GitHub publishes its OpenAPI description in
[github.com/github/rest-api-description](https://github.com/github/rest-api-description):
one 14 MB JSON file per dated API version, OpenAPI 3.0.3, with 831 paths and
1,002 schemas in version 2026-03-10. GitHub promises that **breaking changes
wait for a new dated version**, so inside one version:

- every breaking finding is either a false alarm or a real slip;
- there are no commit messages to go by (each commit is "Update OpenAPI 3.0
  Descriptions"), so each finding was read by hand.

We ran `specprism check` on the last 61 commits that touched version
2026-03-10 (2026-10-30 to 2026-12-21, so 60 pairs), with default settings
and no know-how.

## Results

| | 0.6.0 | 0.7.0 |
|---|---:|---:|
| breaking findings | 8 | **3** |
| commits with breaking findings | 5 | **2** |
| warnings | 24 | 24 |
| info | 800 | 801 |

Each check takes about 3.5 seconds. **The three breaking findings left are
real slips**:

- **2026-11-04:** the `permission` query parameter of
  `GET /repos/{owner}/{repo}/collaborators` lost the value `triage_plus` and
  gained `moderate`. A client that filters by `triage_plus` is now rejected.
  The same rename in the response schema `repository-invitation` is a
  warning, because there clients only read the value.
- **2026-11-05:** the request body of `PATCH /orgs/{org}/properties/schema`
  dropped `source_type` and `url` from its items and added
  `additionalProperties: false`. A client that still sends those fields is
  rejected (the two removals are breaking; the new
  `additionalProperties: false` is a warning).

## What 0.7.0 fixed

The other five were false alarms in 0.6.0:

- **New shared parameters** (2026-12-14 and 2026-12-15, three findings):
  adding a component such as `api:parameters/pull-request-artifact` was
  breaking, because the component itself is `required`. Nothing used it
  before, so it is now info; an endpoint that starts using a required
  parameter is breaking at that endpoint.
- **A `$ref` written out inline** (2026-12-21, two findings): two endpoints
  replaced `$ref: '#/components/parameters/per-page'` with an equal inline
  parameter and a new description. 0.6.0 reported `in` as modified, because
  only components carried `in` and `name`. Inline parameters now carry them
  too, so the change is only the description.

The fix behind the first one also closes a gap in the other direction:
adding a `$ref` to an *existing* required parameter was info in 0.6.0, and
is now breaking, as adding it inline always was. No commit in this window
does that, so the numbers above don't show it; the test suite pins it.

## Warnings

Most of the 24 are enum values added or renamed in data the API writes,
such as new permission or event names. A typed client may meet a value it
doesn't know, which is why they are warnings and not info. To make them fail
the check, as Stripe would, add the rule from the
[Stripe case study](stripe.md#the-endive-release).

## Reproduce

```bash
git clone https://github.com/yamaceay/specprism && cd specprism
bench/github.sh                  # or: bench/github.sh <workdir> <number of commits>
```

The script clones GitHub's repository (history only, no checkout), compares
consecutive commits, prints each commit next to its counts, and writes each
pair's JSON report. `bench/commits.sh` does the same for any OpenAPI file in
a git repository. It isn't part of CI: see
[Contributing](../contributing.md#benchmarks-on-real-apis).
