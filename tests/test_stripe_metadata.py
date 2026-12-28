"""What reaches Stripe as metadata: flat strings, within Stripe's limits.

The PHP and Node packages run the same shared file and the same limit cases.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import fancy_catalog
from fancy_catalog import create_catalog

from .fake_stripe import FakeStripe

CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "stripe-metadata-strings.json").read_text("utf-8")
)


def _keys(count: int) -> dict[str, Any]:
    return {f"k{i}": "v" for i in range(count)}


def _sent(metadata: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """The metadata sent for a product and for a price."""
    stripe = FakeStripe()
    catalog = create_catalog(stripe=stripe)
    product = catalog.create_product("Pro", metadata=metadata)
    parent = catalog.create_product("Parent", external_id="prod_x")
    price = catalog.create_price(parent.id, currency="USD", unit_amount=1, metadata=metadata)
    catalog.sync_product(product)
    catalog.sync_price(price)
    return (
        stripe.calls_to("products", "create")[0].params["metadata"],
        stripe.calls_to("prices", "create")[0].params["metadata"],
    )


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_a_value_is_sent_as_the_shared_text(case: dict[str, Any]) -> None:
    for metadata in _sent({"key": case["value"]}):
        assert metadata["key"] == case["text"]


@pytest.mark.parametrize(
    ("metadata", "message"),
    [
        ({"notes": "é" * 501}, '"notes" is 501 characters'),
        ({"storefront": {"copy": "x" * 500}}, '"storefront" is 511 characters'),
        ({"k" * 41: "v"}, "is 41 characters"),
        ({"a[b]": "v"}, "square brackets"),
        (_keys(50), "at most 50"),
    ],
    ids=["long value", "long nested value", "long key", "bracket in key", "too many keys"],
)
def test_metadata_over_a_limit_is_refused_by_name_before_it_is_sent(
    metadata: dict[str, Any], message: str
) -> None:
    stripe = FakeStripe()
    catalog = create_catalog(stripe=stripe)
    product = catalog.create_product("Pro", metadata=metadata)
    parent = catalog.create_product("Parent", external_id="prod_x")
    price = catalog.create_price(parent.id, currency="USD", unit_amount=1, metadata=metadata)

    for sync in (lambda: catalog.sync_product(product), lambda: catalog.sync_price(price)):
        with pytest.raises(fancy_catalog.StripeMetadataError, match=message):
            sync()
    assert stripe.calls == []


def test_metadata_exactly_at_the_limits_is_accepted() -> None:
    # 48 keys, plus the product id and nothing for the empty lookup key.
    product, _price = _sent({**_keys(47), "k" * 40: "😀" * 500})
    assert product["k" * 40] == "😀" * 500


def test_an_empty_value_does_not_count_because_stripe_treats_it_as_no_key() -> None:
    stripe = FakeStripe()
    catalog = create_catalog(stripe=stripe)
    catalog.sync_product(catalog.create_product("Pro", metadata={**_keys(49), "cleared": ""}))
    assert len(stripe.calls) == 1
