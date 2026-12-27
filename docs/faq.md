# FAQ

## What does specprism do?

specprism normalises OpenAPI 3.x specifications into a stable intermediate representation and diffs them as plain YAML. This makes API changes easier to review than a raw text diff.

## Why normalise a specification before diffing it?

Formatting, ordering, and equivalent representations can create noise. Normalisation keeps the diff focused on changes that matter to API consumers.

## What is an annotation?

An annotation records that a known change has been reviewed. Unannotated changes remain visible so reviewers can decide whether they are safe.

## Can I use specprism in CI?

Yes. Run the diff in CI and fail the job when unreviewed changes appear. See the README for the current command and exit behaviour.

## What should I include in a bug report?

Include a minimal OpenAPI example, the command you ran, the output you saw, and the output you expected. Remove private hostnames, tokens, and customer data.
