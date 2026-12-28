"""Turns a row's metadata into what Stripe accepts: a flat map of strings.

The app's store stays the source of truth and keeps its nested shape. A nested
value goes to Stripe as one JSON string under its top-level key, so it can be
read back whole. What cannot fit is refused by name before it is sent, never cut
short or left out.

``laravel-catalog`` (``StripeMetadata``) and ``@particle-academy/fancy-catalog``
(``stripeMetadata``) give the same strings; all three run
``tests/fixtures/stripe-metadata-strings.json``. Limits:
https://docs.stripe.com/api/metadata
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

__all__ = ["StripeMetadataError", "stripe_metadata"]

_MAX_KEYS = 50
_MAX_KEY_LENGTH = 40
_MAX_VALUE_LENGTH = 500


class StripeMetadataError(ValueError):
    """Product or price metadata does not fit Stripe's limits, so it was not sent."""


def stripe_metadata(
    metadata: Mapping[str, Any] | None, internal: Mapping[str, str]
) -> dict[str, str]:
    """``internal`` holds the package's own keys, which win on a clash.

    ``None`` values are left out: Stripe reads ``""`` as "delete this key" and
    ``"None"`` as text, and a null field means neither.
    """
    out: dict[str, str] = {}

    for key, value in {**(metadata or {}), **internal}.items():
        if value is None:
            continue
        text = value if isinstance(value, str) else _json(value)

        if len(key) > _MAX_KEY_LENGTH:
            raise StripeMetadataError(
                f'Stripe metadata key "{key}" is {len(key)} characters; '
                f"the limit is {_MAX_KEY_LENGTH}."
            )
        if "[" in key or "]" in key:
            raise StripeMetadataError(
                f'Stripe metadata key "{key}" contains square brackets, '
                "which Stripe does not allow."
            )
        if len(text) > _MAX_VALUE_LENGTH:
            raise StripeMetadataError(
                f'Stripe metadata value "{key}" is {len(text)} characters as text; '
                f"the limit is {_MAX_VALUE_LENGTH}."
            )
        out[key] = text

    # Stripe reads an empty value as "no such key", so it takes no room.
    count = sum(1 for text in out.values() if text)
    if count > _MAX_KEYS:
        added = sum(1 for text in internal.values() if text)
        raise StripeMetadataError(
            f"Stripe metadata holds at most {_MAX_KEYS} keys, and this has {count}, "
            f"including the {added} this package adds."
        )

    return out


def _json(value: Any) -> str:
    """``value`` as JavaScript's ``JSON.stringify`` writes it.

    ``json.dumps`` alone differs in its floats: ``5.0`` for ``5``, ``1e-05`` for
    ``0.00001``, ``NaN`` for ``null``.
    """
    if isinstance(value, float):
        return _number(value)
    if isinstance(value, Mapping):
        return "{" + ",".join(f"{_key(k)}:{_json(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list | tuple):
        return "[" + ",".join(_json(item) for item in value) + "]"
    # Text, integers, booleans and None. Anything else is a TypeError.
    return json.dumps(value, ensure_ascii=False)


def _key(key: Any) -> str:
    return json.dumps(key if isinstance(key, str) else _json(key), ensure_ascii=False)


def _number(value: float) -> str:
    if not math.isfinite(value):
        return "null"
    if value == 0:
        return "0"
    # The shortest digits that read back as this float, which JavaScript uses too.
    shortest = Decimal(float.__repr__(value)).normalize()
    if 1e-6 <= abs(value) < 1e21:
        return format(shortest, "f")
    sign, digits, _exponent = shortest.as_tuple()
    text = "".join(map(str, digits))
    fraction = f".{text[1:]}" if len(text) > 1 else ""
    return f"{'-' if sign else ''}{text[0]}{fraction}e{shortest.adjusted():+d}"
