"""The idempotency key of a Stripe create.

When Stripe did the create but its answer was lost, the next sync sends the same key
and gets that object back instead of making a second one.
https://docs.stripe.com/api/idempotent_requests

``laravel-catalog`` (``StripeIdempotencyKey``) and ``@particle-academy/fancy-catalog``
(``stripeIdempotencyKey``) give the same key for the same parameters; all three run
``tests/fixtures/stripe-idempotency-keys.json``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Mapping
from typing import Any, Literal

__all__ = ["stripe_idempotency_key"]

#: Change it whenever the key is made in another way.
_VERSION = "catalog-v1"


def stripe_idempotency_key(
    kind: Literal["product", "price"],
    row_id: str,
    params: Mapping[str, Any],
    replaces: str | None = None,
) -> str | None:
    """Everything the create sends is in the key, because Stripe refuses a used key with
    other parameters. So is the Stripe id being replaced: without it, an amount changed
    and changed back would get the archived first price.

    ``None`` for a row without an id. Two such rows can look the same, and with one key
    Stripe would give both the same object.
    """
    if row_id is None or row_id == "":
        return None

    pairs = sorted(_pairs(params), key=lambda pair: pair[0])
    text = json.dumps(
        [_VERSION, kind, str(row_id), replaces or "", pairs],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"{_VERSION}-{hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()}"


def _pairs(params: Mapping[Any, Any], parent: str = "") -> Iterator[tuple[str, str]]:
    """The parameters as names and texts, the way the Stripe SDK sends them.

    ``("recurring[interval]", "month")``. A number and the same number as text are one
    value to Stripe, and a row read back from a database may hold either.
    """
    for key, value in params.items():
        name = f"{parent}[{key}]" if parent else str(key)
        if value is None:
            continue  # stripe-python leaves it out; the PHP and Node SDKs send "".
        if isinstance(value, Mapping):
            yield from _pairs(value, name)
        elif isinstance(value, list | tuple):
            yield from _pairs(dict(enumerate(value)), name)
        elif isinstance(value, bool):
            yield name, "true" if value else "false"
        else:
            yield name, value if type(value) is str else str(value)
