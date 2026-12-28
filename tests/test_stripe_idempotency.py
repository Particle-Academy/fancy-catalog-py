"""The idempotency key on every create, so a create whose answer was lost is not done twice.

The PHP and Node versions of this package run the same cases.
"""

from __future__ import annotations

import json
import re
from copy import copy
from pathlib import Path
from typing import Any

import pytest

from fancy_catalog import Catalog, Price, Product, create_catalog
from fancy_catalog.stripe_idempotency_key import stripe_idempotency_key

from .fake_stripe import FakeStripe, StripeApiError

KEY = re.compile(r"catalog-v1-[0-9a-f]{64}")
CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "stripe-idempotency-keys.json").read_text("utf-8")
)


def _set_up(**fields: Any) -> tuple[FakeStripe, Catalog, Price]:
    stripe = FakeStripe()
    catalog = create_catalog(stripe=stripe)
    product = catalog.create_product("Pro", external_id="prod_x")
    price = {"currency": "USD", "unit_amount": 1900, "recurring_interval": "month", **fields}
    return stripe, catalog, catalog.create_price(product.id, **price)


def _keys(stripe: FakeStripe, service: str) -> list[str]:
    """The key of each create, having checked that every create sent one."""
    creates = stripe.calls_to(service, "create")
    keys = [(call.options or {}).get("idempotency_key") for call in creates]
    assert all(key and KEY.fullmatch(key) for key in keys), keys
    return keys


def test_a_product_is_sent_again_with_the_same_key_after_a_timeout() -> None:
    stripe, catalog, _price = _set_up()
    product = catalog.create_product("New", metadata={"tier": 2})
    stripe.errors["products.create"] = TimeoutError("Timed out")
    with pytest.raises(TimeoutError):
        catalog.sync_product(product)

    stripe.errors.clear()
    catalog.sync_product(copy(product))

    first, second = _keys(stripe, "products")
    assert second == first


@pytest.mark.parametrize("replaces", [None, "price_old"], ids=["a new price", "a replacement"])
def test_a_price_is_sent_again_with_the_same_key_after_a_timeout(replaces: str | None) -> None:
    stripe, catalog, price = _set_up(external_id=replaces)
    stripe.prices_data["price_old"] = {"id": "price_old", "currency": "usd", "unit_amount": 500}
    stripe.errors["prices.create"] = TimeoutError("Timed out")
    with pytest.raises(TimeoutError):
        catalog.sync_price(price)

    stripe.errors.clear()
    catalog.sync_price(copy(price))

    first, second = _keys(stripe, "prices")
    assert second == first


def test_another_key_is_sent_when_the_amount_changed_after_a_timeout() -> None:
    stripe, catalog, price = _set_up()
    stripe.errors["prices.create"] = TimeoutError("Timed out")
    with pytest.raises(TimeoutError):
        catalog.sync_price(price)

    stripe.errors.clear()
    price.unit_amount = 2900
    catalog.sync_price(price)

    assert len(set(_keys(stripe, "prices"))) == 2


def test_three_keys_are_sent_when_an_amount_changes_and_changes_back() -> None:
    stripe, catalog, price = _set_up()
    for amount in (1900, 2900, 1900):
        price.unit_amount = amount
        catalog.sync_price(price)

    first, _second, third = stripe.calls_to("prices", "create")
    assert third.params == first.params
    assert len(set(_keys(stripe, "prices"))) == 3


def test_another_key_is_sent_when_stripe_says_the_price_is_missing() -> None:
    stripe, catalog, price = _set_up()
    catalog.sync_price(price)
    stripe.errors["prices.retrieve"] = StripeApiError("No such price", code="resource_missing")
    catalog.sync_price(price)

    first, second = stripe.calls_to("prices", "create")
    assert second.params == first.params
    assert len(set(_keys(stripe, "prices"))) == 2


def test_a_row_without_an_id_is_sent_without_a_key() -> None:
    stripe, catalog, _price = _set_up()

    catalog.sync_product(Product(id="", name="No id"))

    assert [call.options for call in stripe.calls_to("products", "create")] == [None]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_key_is_the_same_in_every_language(case: dict[str, Any]) -> None:
    key = stripe_idempotency_key(case["kind"], case["id"], case["params"], case["replaces"])
    assert key == case["key"]
