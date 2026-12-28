"""What a sync does to a price Stripe already has.

The PHP and Node versions of this package run the same cases.
"""

from __future__ import annotations

from typing import Any

import pytest

from fancy_catalog import Catalog, Price, create_catalog

from .fake_stripe import FakeStripe, StripeApiError

SERVER_ERROR = StripeApiError("Oops")
MISSING = StripeApiError("No such price", code="resource_missing")
FAILURES = {
    "timeout": TimeoutError("Timed out"),
    "rate limit": StripeApiError("Slow down", code="rate_limit"),
    "wrong key": StripeApiError("Invalid API Key"),
    "server error": SERVER_ERROR,
}


def _set_up(
    stored: dict[str, Any] | None = None, at_stripe: dict[str, Any] | None = None
) -> tuple[FakeStripe, Catalog, Price]:
    """A stored price, and the one Stripe holds for it."""
    stripe = FakeStripe()
    stripe.prices_data["price_old"] = {
        "id": "price_old",
        "active": True,
        "currency": "usd",
        "unit_amount": 1900,
        "billing_scheme": "per_unit",
        "tiers_mode": None,
        "transform_quantity": None,
        "custom_unit_amount": None,
        "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
        **(at_stripe or {}),
    }
    catalog = create_catalog(stripe=stripe)
    product = catalog.create_product("Pro", external_id="prod_x")
    fields: dict[str, Any] = {
        "external_id": "price_old",
        "currency": "USD",
        "unit_amount": 1900,
        "recurring_interval": "month",
        **(stored or {}),
    }
    return stripe, catalog, catalog.create_price(product.id, **fields)


def _stored_id(catalog: Catalog, price: Price) -> str | None:
    row = catalog.prices.find(price.id)
    assert row is not None
    return row.external_id


def test_a_price_stripe_says_is_missing_is_created_again() -> None:
    stripe, catalog, price = _set_up()
    stripe.errors["prices.retrieve"] = MISSING

    catalog.sync_price(price)

    assert len(stripe.calls_to("prices", "create")) == 1
    assert _stored_id(catalog, price) != "price_old"


@pytest.mark.parametrize("error", FAILURES.values(), ids=FAILURES)
def test_a_failed_read_makes_no_second_price(error: Exception) -> None:
    stripe, catalog, price = _set_up()
    stripe.errors["prices.retrieve"] = error

    with pytest.raises(type(error)) as raised:
        catalog.sync_price(price)

    assert raised.value is error
    assert stripe.calls_to("prices", "create") == []
    assert _stored_id(catalog, price) == "price_old"


@pytest.mark.parametrize("error", [*FAILURES.values(), MISSING], ids=[*FAILURES, "missing"])
def test_a_failed_update_makes_no_second_price(error: Exception) -> None:
    stripe, catalog, price = _set_up()
    stripe.errors["prices.update"] = error

    with pytest.raises(type(error)) as raised:
        catalog.sync_price(price)

    assert raised.value is error
    assert stripe.calls_to("prices", "create") == []
    assert _stored_id(catalog, price) == "price_old"


def test_a_price_that_cannot_be_archived_gets_no_replacement() -> None:
    stripe, catalog, price = _set_up({"unit_amount": 2900})
    stripe.errors["prices.update"] = SERVER_ERROR

    with pytest.raises(StripeApiError):
        catalog.sync_price(price)

    assert stripe.calls_to("prices", "create") == []
    assert _stored_id(catalog, price) == "price_old"


def test_a_failed_replacement_is_tried_once_and_the_next_sync_makes_it() -> None:
    stripe, catalog, price = _set_up({"unit_amount": 2900})
    stripe.errors["prices.create"] = SERVER_ERROR

    with pytest.raises(StripeApiError):
        catalog.sync_price(price)
    assert len(stripe.calls_to("prices", "create")) == 1
    assert _stored_id(catalog, price) == "price_old"

    stripe.errors.clear()
    catalog.sync_price(price)
    assert len(stripe.calls_to("prices", "create")) == 2
    assert _stored_id(catalog, price) != "price_old"


# The shape Stripe returns tiers in is not the shape it takes them in.
TIERED_AT_STRIPE = {
    "unit_amount": None,
    "billing_scheme": "tiered",
    "tiers_mode": "graduated",
    "tiers": [
        {
            "flat_amount": None,
            "flat_amount_decimal": None,
            "unit_amount": 500,
            "unit_amount_decimal": "500",
            "up_to": 10,
        },
        {
            "flat_amount": 1000,
            "flat_amount_decimal": "1000",
            "unit_amount": None,
            "unit_amount_decimal": "0.5",
            "up_to": None,
        },
    ],
}


def _tiered(*tiers: dict[str, Any]) -> tuple[FakeStripe, Catalog, Price]:
    stored = {
        "unit_amount": None,
        "billing_scheme": "tiered",
        "tiers_mode": "graduated",
        "tiers": list(tiers),
    }
    return _set_up(stored, TIERED_AT_STRIPE)


@pytest.mark.parametrize(
    ("first", "last"),
    [
        (
            {"up_to": 10, "unit_amount": 500},
            {"up_to": "inf", "flat_amount": 1000, "unit_amount_decimal": "0.5"},
        ),
        (
            {"unit_amount_decimal": "500.00", "flat_amount": 0, "up_to": 10},
            {"unit_amount_decimal": "0.50", "flat_amount": 1000, "up_to": None},
        ),
    ],
    ids=["as Stripe takes them", "written another way"],
)
def test_a_tiered_price_whose_tiers_did_not_change_is_kept(
    first: dict[str, Any], last: dict[str, Any]
) -> None:
    stripe, catalog, price = _tiered(first, last)

    catalog.sync_price(price)

    assert stripe.calls_to("prices", "create") == []
    assert _stored_id(catalog, price) == "price_old"
    assert stripe.calls_to("prices", "update")[0].params["active"] is True


@pytest.mark.parametrize(
    "last",
    [
        {"up_to": "inf", "flat_amount": 1000, "unit_amount_decimal": "0.6"},
        {"up_to": "inf", "flat_amount": 2000, "unit_amount_decimal": "0.5"},
        {"up_to": 20, "flat_amount": 1000, "unit_amount_decimal": "0.5"},
    ],
    ids=["unit amount", "flat amount", "limit"],
)
def test_a_tiered_price_whose_tiers_changed_is_replaced(last: dict[str, Any]) -> None:
    stripe, catalog, price = _tiered({"up_to": 10, "unit_amount": 500}, last)

    catalog.sync_price(price)

    assert len(stripe.calls_to("prices", "create")) == 1
    assert [call.args for call in stripe.calls_to("prices", "update")] == [
        ("price_old", {"active": False})
    ]


@pytest.mark.parametrize(("minimum", "created"), [(500, 0), (600, 1)], ids=["the same", "changed"])
def test_a_customer_chosen_amount_is_replaced_only_when_its_limits_changed(
    minimum: int, created: int
) -> None:
    stripe, catalog, price = _set_up(
        {"unit_amount": None, "custom_unit_amount": {"enabled": True, "minimum": minimum}},
        {
            "unit_amount": None,
            "custom_unit_amount": {"maximum": None, "minimum": 500, "preset": None},
        },
    )

    catalog.sync_price(price)

    assert len(stripe.calls_to("prices", "create")) == created


ONE_TIME: dict[str, Any] = {"type": "one_time", "recurring_interval": None}


@pytest.mark.parametrize(
    ("stored", "at_stripe", "created"),
    [(ONE_TIME, {}, 1), ({}, {"recurring": None}, 1), (ONE_TIME, {"recurring": None}, 0)],
    ids=["to one-time", "to recurring", "still one-time"],
)
def test_a_price_switched_between_recurring_and_one_time_is_replaced(
    stored: dict[str, Any], at_stripe: dict[str, Any], created: int
) -> None:
    stripe, catalog, price = _set_up(stored, at_stripe)

    catalog.sync_price(price)

    creates = stripe.calls_to("prices", "create")
    assert len(creates) == created
    assert (_stored_id(catalog, price) == "price_old") is (created == 0)
    if created:
        updates = stripe.calls_to("prices", "update")
        assert [call.args for call in updates] == [("price_old", {"active": False})]
        assert ("recurring" in creates[0].params) is price.is_recurring


def test_a_one_time_price_is_created_without_a_type_which_stripe_does_not_know() -> None:
    stripe, catalog, price = _set_up({**ONE_TIME, "external_id": None})

    catalog.sync_price(price)

    assert not {"type", "recurring"} & stripe.calls_to("prices", "create")[0].params.keys()


@pytest.mark.parametrize(
    ("lookup_key", "sent"),
    [("pro-monthly", {"lookup_key": "pro-monthly", "transfer_lookup_key": True}), (None, {})],
    ids=["a key", "no key"],
)
def test_a_lookup_key_is_sent_when_only_that_changed(
    lookup_key: str | None, sent: dict[str, Any]
) -> None:
    stripe, catalog, price = _set_up({"lookup_key": lookup_key})

    catalog.sync_price(price)

    assert stripe.calls_to("prices", "create") == []
    update = stripe.calls_to("prices", "update")[0].params
    assert {k: v for k, v in update.items() if k not in ("active", "metadata")} == sent


def test_a_removed_description_is_cleared_and_unmanaged_fields_are_left_alone() -> None:
    stripe, catalog, _price = _set_up()
    fields: dict[str, Any] = {"description": None, "unit_label": None, "images": None}
    catalog.sync_product(catalog.create_product("Pro", external_id="prod_y", **fields))

    sent = stripe.calls_to("products", "update")[0].params
    assert sent["description"] == ""
    assert not {"unit_label", "images"} & sent.keys()


def test_fields_the_app_emptied_are_cleared_at_stripe() -> None:
    stripe, catalog, _price = _set_up()
    fields: dict[str, Any] = {"description": "", "unit_label": "", "images": []}
    catalog.sync_product(catalog.create_product("Pro", external_id="prod_y", **fields))

    sent = stripe.calls_to("products", "update")[0].params
    assert {key: sent.get(key) for key in fields} == dict.fromkeys(fields, "")
    # Stripe documents no way to clear this one.
    assert "statement_descriptor" not in sent


def test_set_fields_are_sent_and_empty_ones_left_out_of_a_new_product() -> None:
    stripe, catalog, _price = _set_up()
    fields: dict[str, Any] = {
        "description": "All of it",
        "unit_label": "seat",
        "images": ["https://example.com/a.png"],
    }
    catalog.sync_product(catalog.create_product("Pro", external_id="prod_y", **fields))
    catalog.sync_product(catalog.create_product("New", description="", unit_label="", images=[]))

    sent = stripe.calls_to("products", "update")[0].params
    assert {key: sent.get(key) for key in fields} == fields
    assert not fields.keys() & stripe.calls_to("products", "create")[0].params.keys()
