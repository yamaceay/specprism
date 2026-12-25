"""
vocabulary.py  -  The attr names every reader shares, and what an absent attr means.

Attrs that describe data use JSON Schema 2020-12 keyword names, as the OpenAPI
extractor emits them: ``type``, ``format``, ``enum`` (``const`` is folded to a
one-value ``enum``), ``minimum``, ``maximum``, ``exclusiveMinimum``,
``exclusiveMaximum``, ``minLength``, ``maxLength``, ``pattern``, ``multipleOf``,
``minItems``, ``maxItems``, ``additionalProperties`` (when boolean) and
``nullable``.  On members, ``required: true``, and ``alias`` for the wire name
when it differs from the member's name.  ``type`` may be spelled in the
reader's own language (``int``, ``Decimal``): know-how's type map translates
it (see typemap.py).

An attr at its default value is left out, so an absent attr means its
default: flags (``required``, ``nullable``, ``deprecated``…) are false,
``additionalProperties`` and the other "any" keywords are true, ``minLength``,
``minItems`` and ``minProperties`` are 0.  Comparing sources goes through
:func:`absent`, so ``additionalProperties: false`` on one side differs from
nothing on the other.
"""

from __future__ import annotations

from typing import Any

from .ir import AttrValue

FALSE_BY_DEFAULT = frozenset({"deprecated", "nullable", "readOnly", "writeOnly", "uniqueItems",
                              "required", "allowEmptyValue", "allowReserved",
                              "exclusiveMinimum", "exclusiveMaximum"})
ANY_BY_DEFAULT = frozenset({"additionalProperties", "unevaluatedProperties", "additionalItems",
                            "unevaluatedItems", "items", "propertyNames"})   # true / {} = absent
ZERO_BY_DEFAULT = frozenset({"minLength", "minItems", "minProperties"})


def is_default(key: str, v: Any) -> bool:
    """True if schema keyword *key* is set to the value it has when absent."""
    if key in ANY_BY_DEFAULT:
        return v is True or (isinstance(v, dict) and not v)
    return key in ZERO_BY_DEFAULT and type(v) is int and v == 0


def absent(key: str) -> AttrValue:
    """The value an absent attr *key* stands for: true, 0, or None (no value; false for flags)."""
    return True if key in ANY_BY_DEFAULT else 0 if key in ZERO_BY_DEFAULT else None
