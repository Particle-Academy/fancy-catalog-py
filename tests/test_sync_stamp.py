"""``last_synced_at`` when a row changes while a sync is running."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

import pytest

from fancy_catalog import (
    Catalog,
    InMemoryPriceStore,
    InMemoryProductStore,
    Price,
    Product,
    create_catalog,
)

from .fake_stripe import FakeStripe


class CopyingProducts(InMemoryProductStore):
    """Hands out copies, as a database does. The defaults share references."""

    def find(self, product_id: str, *, with_trashed: bool = False) -> Product | None:
        return deepcopy(super().find(product_id, with_trashed=with_trashed))

    def save(self, product: Product) -> Product:
        super().save(deepcopy(product))
        return product


class CopyingPrices(InMemoryPriceStore):
    def find(self, price_id: str, *, with_trashed: bool = False) -> Price | None:
        return deepcopy(super().find(price_id, with_trashed=with_trashed))

    def for_product(self, product_id: str, *, with_trashed: bool = False) -> list[Price]:
        return deepcopy(super().for_product(product_id, with_trashed=with_trashed))

    def save(self, price: Price) -> Price:
        super().save(deepcopy(price))
        return price


@pytest.fixture(params=["shared references", "copies"])
def shop(request: pytest.FixtureRequest) -> tuple[FakeStripe, Catalog, Product, Price]:
    stripe = FakeStripe()
    stores: dict[str, Any] = (
        {"products": CopyingProducts(), "prices": CopyingPrices()}
        if request.param == "copies"
        else {}
    )
    catalog = create_catalog(stripe=stripe, **stores)
    product = catalog.create_product("Pro")
    price = catalog.create_price(product.id, currency="USD", unit_amount=1900)
    return stripe, catalog, product, price


def _during(service: Any, method: str, edit: Callable[[], None]) -> None:
    """Run ``edit`` while the next call to a Stripe method is in flight."""
    call = getattr(service, method)

    def once(*args: Any, **kwargs: Any) -> Any:
        setattr(service, method, call)
        # The request has left with the old values; the edit lands before the answer.
        args = deepcopy(args)
        edit()
        return call(*args, **kwargs)

    setattr(service, method, once)


def _rename(catalog: Catalog, product_id: str) -> None:
    row = catalog.products.find(product_id)
    assert row is not None
    row.name = "Pro Max"
    catalog.products.save(row)


def test_an_unchanged_product_and_its_prices_are_stamped(shop) -> None:  # type: ignore[no-untyped-def]
    _stripe, catalog, product, price = shop
    catalog.sync_product_and_prices(product)

    assert catalog.products.find(product.id).last_synced_at is not None
    assert catalog.prices.find(price.id).last_synced_at is not None
    assert catalog.is_out_of_sync(catalog.products.find(product.id)) is False


def test_a_product_edited_during_the_sync_keeps_the_edit_and_is_not_stamped(shop) -> None:  # type: ignore[no-untyped-def]
    stripe, catalog, product, _price = shop
    _during(stripe.products, "create", lambda: _rename(catalog, product.id))

    catalog.sync_product_and_prices(product)

    after = catalog.products.find(product.id)
    assert stripe.calls_to("products", "create")[0].params["name"] == "Pro"
    assert after.name == "Pro Max"
    assert after.external_id
    assert after.last_synced_at is None
    assert catalog.is_out_of_sync(after) is True


def test_a_price_edited_during_the_sync_keeps_the_edit_and_is_not_stamped(shop) -> None:  # type: ignore[no-untyped-def]
    stripe, catalog, product, price = shop

    def reprice() -> None:
        row = catalog.prices.find(price.id)
        row.unit_amount = 2900
        catalog.prices.save(row)

    _during(stripe.prices, "create", reprice)
    catalog.sync_product_and_prices(product)

    after = catalog.prices.find(price.id)
    assert after.unit_amount == 2900
    assert after.external_id
    assert after.last_synced_at is None
    assert catalog.products.find(product.id).last_synced_at is not None


def test_an_earlier_stamp_that_would_hide_the_edit_is_cleared(shop) -> None:  # type: ignore[no-untyped-def]
    stripe, catalog, product, _price = shop
    catalog.sync_product_and_prices(product)

    # `_rename` leaves `updated_at` alone, as an app that does not maintain it does.
    _during(stripe.products, "update", lambda: _rename(catalog, product.id))
    catalog.sync_product_and_prices(catalog.products.find(product.id))

    assert catalog.is_out_of_sync(catalog.products.find(product.id)) is True


def test_a_price_added_after_the_prices_were_sent_is_not_stamped(shop) -> None:  # type: ignore[no-untyped-def]
    stripe, catalog, product, _price = shop
    added: list[Price] = []
    _during(
        stripe.prices,
        "create",
        lambda: added.append(catalog.create_price(product.id, currency="USD", unit_amount=5)),
    )

    catalog.sync_product_and_prices(product)

    row = catalog.prices.find(added[0].id)
    assert row.external_id is None
    assert row.last_synced_at is None
