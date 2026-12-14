"""
specprism.core.knowhow  -  Know-how v3: what people know about changes, matched by selector.

.. code-block:: yaml

    version: 3
    entries:
      - id: pm-oneof
        kind: known_change
        match: "api:schemas/PaymentMethod"      # selector pattern
        ops: [added, removed, modified]         # optional
        versions: {from: "1.0.0", to: "2.0.0"}  # optional; info.version of A / B
        reason: Merged-fields object replaced by oneOf.
        refs: ["ADR-012"]
        provenance: {source: human, author: jane}   # ai-draft: model, quote, reviewed_by
        scope: new                              # optional; see "Scope"

Kinds
-----
``note``          text shown next to matching changes.
``known_change``  explains matching changes (``ops`` / ``versions`` filters).
``suppress``      removes matching changes from the gate (still reportable).
``equivalence``   ``a`` (in A) and ``b`` (in B) are the same thing: explains
                  ``removed`` under ``a``, ``added`` under ``b`` and ``renamed``
                  from ``a`` to ``b``.  With ``map`` / ``compare`` it is
                  instead a drift check (:mod:`.drift`).
``expect``        ``selector`` must (``exists: true``) or must not exist in B.

Scope
-----
Any entry may set ``scope: new``: it then applies only while it is new,
i.e. while the base revision's know-how has no entry with its ``id``.  An
entry that explained a change in one pull request or release so stops
explaining later changes at the same selectors once it is merged or
released.  ``scope: always`` (the default) applies whenever it matches.

Modules
-------
:mod:`.model`    the file format: entry models, validation, loading, scope
:mod:`.match`    which entries explain / suppress / annotate a change (``explain``)
:mod:`.link`     selectors with ``{name}`` captures
:mod:`.drift`    spec <-> code drift checks
:mod:`.lint`     static checks
:mod:`.migrate`  v2 -> v3 conversion
"""

from .drift import drift
from .link import Captures, Link, link
from .lint import Issue, lint
from .match import Explanation, Status, explain, stale, version, violations
from .migrate import Migration, migrate
from .model import (
    Entry,
    Equivalence,
    Expect,
    Knowhow,
    KnownChange,
    Note,
    PatternText,
    Provenance,
    SelectorText,
    Suppress,
    Versions,
    entry_ids,
)

__all__ = [
    "Captures", "Entry", "Equivalence", "Expect", "Explanation", "Issue", "Knowhow", "KnownChange", "Link",
    "Migration", "Note", "PatternText", "Provenance", "SelectorText", "Status", "Suppress", "Versions",
    "drift", "entry_ids", "explain", "link", "lint", "migrate", "stale", "version", "violations",
]
