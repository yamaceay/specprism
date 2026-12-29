# 0008. A ref into a schema points at its node

**Status:** accepted

## Context

A `$ref` to a component (`#/components/schemas/Pet`) becomes a `ref` attr
pointing at the component's node, which is emitted once. Every other ref
was copied where it is written, including refs into a schema, such as
`#/components/schemas/Pet/properties/name`. Such refs are common in specs
that had duplicate schemas removed by a tool: APIs.guru writes them in many
Azure specs.

Copying is fine for one ref. But a copied part can hold more refs into
other parts, and each copy is copied again, so the tree grows
exponentially. A 262 KB Azure spec became 15.8 million lines and took
283 seconds to extract, and two specs ran out of memory. The copies added
nothing: the part they copy is already in the tree, inside its schema,
just as a component is.

## Decision

A `$ref` into a schema of the spec itself becomes a `ref` attr pointing at
the node it names, the same way a component ref does:
`#/components/schemas/Pet/properties/name` becomes
`ref: api:schemas/Pet/properties/name`. Pointer segments map onto the
tree's names: `properties/<name>`, `items`, and an `allOf` index becomes
the member's name. A member named by its position (`[1]`) is still
copied, because canonicalization can shift positions: `fold_nulls` drops a
`null` member before members are named. Canonicalization can fold away the named node, for
example a one-member `allOf`. Then the ref stays as a `$ref` attr holding
the pointer, the form already used for refs the tree can't resolve.

A node that refers to a property doesn't take that property's `required`,
because `required` belongs to the property's place in its parent. Policies
and drift checks read a use site through its `ref`, so without this
exception a ref to a required property would make an optional one look
required.

For `@used_in`, such a ref counts as a use of the whole component it
starts in. A request that refers into a response schema therefore makes
that schema `input` too. This may judge more strictly than needed, but it
never misses a break the copy used to catch.

`expand_refs` still copies these refs, as it copies components.

## Consequences

- This departs from ADR 0002's rule that a new behaviour comes with the
  current one as the default. The current behaviour couldn't finish on
  real specs, and it stays available as `expand_refs`.
- For specs with such refs, the tree changes: the use site holds a `ref`
  instead of a copy. A change inside the target is reported once, where it
  is defined, as for components. Stored baselines of such specs show the
  change once, on the next run.
- Refs into anything other than a schema (path items, parameters,
  responses) are still copied.
