# Changelog

All notable changes to `fancy-catalog` (Python) are documented here, in
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format.

This package is pre-1.0, so **breaking changes land in MINOR releases**. The
version number is not a promise it can yet keep; the entries are.

## [Unreleased]

## [0.4.2] - 2026-12-28

### Fixed

- **A lost answer from Stripe no longer makes a second product or price.** When Stripe
  created one but the answer never arrived, for example after a timeout, the next sync
  created another. Every create now carries an idempotency key, so the next sync gets the
  first one back.

  What to do: nothing to turn on. After an error, sync again within 24 hours and before
  you edit the product or price: Stripe may forget the key after that, and changed
  fields count as a new create. Two things to know during those 24 hours. If Stripe
  answered a create with a server error (500), it repeats that error to every retry, so
  look in the Stripe Dashboard for what was made. And if you delete a product at Stripe
  and clear its `external_id`, an unchanged product gets the deleted id back: change a
  field, such as its metadata, before you sync.

  If you pass your own object as the Stripe client, its `products.create` and
  `prices.create` must accept the second argument, `options`, that `StripeLike` declares,
  and pass it on: the key is there.

## [0.4.1] - 2026-12-28

**If you have tiered prices, or prices where the customer chooses the amount:** until
now every sync replaced those prices at Stripe. You may find archived copies there, and
subscriptions on older copies keep running on them.

### Fixed

- **A Stripe error no longer makes a second price.** `sync_price` took every error as
  "Stripe does not have this price" and created another one: after a timeout, a rate
  limit or a wrong key. Now it creates a price again only when Stripe says it
  does not exist (`resource_missing`). Any other error is raised, and `external_id` stays
  as it was.

  What to do: usually nothing. Be ready for `sync_price` to raise Stripe's error, and sync
  again. If you wrap the Stripe client and raise your own errors, keep Stripe's `code` on
  them: that is how a missing price is recognised.

  To find second prices that were already made, list the active ones that share a
  `price_id`. This only reads:

  ```python
  from collections import defaultdict

  from fancy_catalog.stripe_client import stripe_get

  active = defaultdict(list)
  prices = client.v1.prices.list({"active": True, "limit": 100})
  for price in prices.auto_paging_iter():
      if price_id := stripe_get(price.metadata, "price_id"):
          active[price_id].append(price.id)
  duplicates = {key: ids for key, ids in active.items() if len(ids) > 1}
  ```

  Per `price_id`, the price in your own `external_id` is the current one. Look at the
  subscriptions on the others before you archive them in Stripe: a customer on an
  old price keeps paying it.
- **A tiered price is no longer replaced on every sync.** Stripe leaves the tiers out
  of its answer unless they are asked for, and returns them in another form, so they
  always looked changed: each sync archived the price and made a new one. The same
  happened to a price where the customer chooses the amount. Nothing to do. The
  archived copies can stay.
- **A removed description is now removed at Stripe too.** It was left out of the
  update, so Stripe kept the old one. Usually nothing to do. If somebody typed a
  description only in Stripe's dashboard, put it in your app before the next sync, which
  clears it otherwise.
- **An emptied unit label or image list is now cleared at Stripe too.** Only an empty
  string or an empty list clears it. `None` means your app does not manage the field, and
  what Stripe has stays. Nothing to do if you store `None`. If you store an empty value and
  keep the real one only in Stripe's dashboard, store `None` instead. A statement
  descriptor cannot be cleared at Stripe.
- **A price switched between recurring and one-time is now replaced at Stripe,** like any
  other change of pricing. Switching to one-time was never noticed. Usually nothing to
  do. A price you switched earlier is replaced on its next sync.

## [0.4.0] - 2026-12-28

**If you sell in Ugandan shillings (UGX), check your prices before you upgrade.
If you have no UGX prices, do nothing.**

Stripe takes UGX amounts with two decimals that are always 00: 5 UGX is `500`
([special cases](https://docs.stripe.com/currencies#special-cases)). This package
treated UGX as a currency without decimals. So a price stored as `5000` to mean
5,000 UGX has been charging 50 UGX. Upgrading does not change the stored number or
what Stripe charges for it, but the same price now also reads as 50 UGX.

To list them (this only reads):

```python
[price for price in catalog.prices.all() if price.currency.upper() == "UGX"]
```

Each of them charges its amount divided by 100. Compare that with the price you meant:

- If they match, leave the price alone.
- If you meant 100 times more, multiply the amount by 100, once, and sync the
  product. Do the same for amounts in its tiers or custom amount. A Stripe price
  cannot be edited, so the sync archives the old one and creates a new one.
  Subscriptions already running stay on the old price until you move them.
- An amount that is not a multiple of 100 is wrong either way: UGX has no fractions.

This includes prices made with `create_price(amount="5000", currency="UGX")`, which
stored `5000`.

### Fixed

- **BREAKING for UGX:** `currency_exponent("UGX")` is now `2`, not `0`, and UGX
  is no longer in `ZERO_DECIMAL_CURRENCIES`.
  `to_minor_units("5000", currency_exponent("UGX"))` is `500000`, and
  `format_minor_units(5000, currency_exponent("UGX"))` is `"50.00"`.
  If you multiply UGX amounts by 100 yourself to correct for the old answer, stop
  when you upgrade.
- `create_price(amount="5000", currency="UGX")` now stores `500000`, so Stripe
  charges 5,000 UGX. It refuses a fraction of UGX or ISK, such as `amount="5.50"`,
  with `MoneyPrecisionError`. It accepted ISK fractions before, although Stripe
  cannot charge them.

### Added

- `to_minor_units_for("5000", "UGX")` converts an amount in a named currency. It refuses
  a fraction the currency cannot have, such as `5.50` UGX, ISK or JPY, with
  `MoneyPrecisionError`. `to_minor_units` takes only a number of decimals, so it cannot
  tell UGX from USD and accepts `5.50`. `WHOLE_UNIT_CURRENCIES` lists ISK
  and UGX. Nothing to do; use it where you convert what a person typed.

### Changed

- Tests: the fancy-conformance pin moved to 0.74.0, which has eight new rows for UGX,
  ISK, HUF and TWD (dev-only). Nothing to do.

## [0.3.0] - 2026-12-28

### Fixed

- A product or price edited while `sync_product_and_prices` was running was
  marked as synced (`last_synced_at`) although Stripe never got the edit, and so
  was a price added during the run. Such a row is no longer stamped, and an
  earlier stamp that would hide the edit is cleared. Nothing to do.
- An edit made while Stripe was creating the product or price was overwritten in
  a store that returns copies, such as a database, when the new Stripe id was
  saved. The id is now saved onto the edited row. Nothing to do; a sync reads
  your store a few more times than before.
- Nested metadata now reaches Stripe as the same JSON text the PHP and Node
  packages send: keys keep their order, there are no spaces after separators,
  non-ASCII text is not escaped, and `5.0` is sent as `5`. Nothing to do if you
  parse the value. If you compare it as raw text, `["a", "b"]` is now `["a","b"]`.
- Metadata over Stripe's limits (50 keys, 40-character keys, 500-character
  values, no square brackets in keys) is refused with the new
  `StripeMetadataError`, which names the key, before that product or price is
  sent. If you catch Stripe's own error for this case, catch the new one too.

### Changed

- Tests: the fancy-conformance pin moved from 0.71.0 to 0.73.0 (dev-only). No runtime change; nothing to do.
- Tests: the fancy-conformance pin moved from 0.70.0 to 0.71.0 (dev-only). No runtime change; nothing to do.

## [0.2.1] - 2026-12-26

### Changed

- Tests: the fancy-conformance pin moved from 0.64.0 to 0.70.0 (dev-only). No runtime change; nothing to do.
- Docs: the README and the `money` module no longer say that the PHP and Node
  versions leave decimal conversion to the application. Both now have it. No
  code changed; nothing to do.
- CI: the fancy-conformance pin moved v0.62.0 to v0.64.0 (CI checkout ref and `PINNED_SUITE_VERSION`). CI-only; no runtime change, nothing to do.

- **CI: the lab-certificate gate verifies against the lab's rotated key list.**
  The lab's first signing key is retired: certificates it already issued still
  verify, and nothing new it signs ever can. Consumers do nothing.

- **Releases need a lab-run certificate.** `publish.yml` gains a read-only
  `lab-certificate` job that every publishing job needs: a tag is published only
  when the fancy-labs lab has certified that exact version and commit. Consumers
  do nothing; this changes how releases are cut, not what the package does.
- Rebranded the display name to Fancy Dev Kit (README and package description). Package names, the npm scope, URLs and the `fancy-ui` MCP id are unchanged.
- **Docs:** `AGENTS.md` is now the guide to using this package (install, its entries on the Fancy MCP catalog server, API essentials, traps). The contributor notes it held moved to `CONTRIBUTING.md`, and `CLAUDE.md` is now a symlink to it. The README points to the MCP server and to `AGENTS.md`. No code changed; nothing to do.
- CI: re-pin org third-party allowlist to 2614224
- Conformance fixtures 0.62.0: the shared money rows are now pinned at fancy-conformance 0.62.0 (was 0.22.1), in the CI checkout ref and `PINNED_SUITE_VERSION`. Test-only; no runtime change, nothing to do.

### Fixed

- **`__version__` reported 0.1.0 from a 0.2.0 package.** A literal with nothing comparing it to `pyproject.toml`. It now reads the installed distribution metadata, and `test_version_metadata.py` fails if a literal comes back.
- **`src/fancy_catalog/__init__.py` failed `ruff check` and `ruff format --check`** (one blank line, not two, before `_installed_version`). Whitespace only, no behaviour change, nothing to do. Unseen because the Tests workflow was already red for an unrelated reason: its lint step was linting the sibling repositories CI checks out into the workspace.

## [0.2.0] - unreleased

Matches `laravel-catalog` 0.13.0 and `@particle-academy/fancy-catalog` 0.6.0.
Argument: `.ai/plans/fancy-commerce-gating-rulings.md`.

### Fixed

- **BREAKING: `Price.unit_amount` is `int | None`.** A tiered price could not be
  represented. Stripe sets **no** unit amount on a `tiered` or
  `custom_unit_amount` price -- the tiers carry the money -- and this package
  models `tiers`, `tiers_mode` and `custom_unit_amount`, sends them and compares
  them on the way back, then made every one of them impossible one field away.

  It is **omitted from the Stripe payload entirely** when `None`: not sent as
  null, which is an API error alongside `tiers`, and emphatically not as 0,
  which is a free price.

  `create_price` relaxes its "give exactly one of unit_amount / amount" guard
  **only** for a tiered or custom-amount price. A price that is neither and has
  no amount is still a mistake, so it still raises.

  **What to do:** narrow with `?? 0` only where a missing amount genuinely means
  free -- for a tiered price it does not.

- **`_pricing_changed` compared unit amounts with `!=`.** Prices are immutable,
  so a false difference archives a live price and creates a replacement -- a
  churned id and orphaned references, silently. The new exported `same_amount()`
  normalises to an integer and keeps `None` distinct from `0`: one means "the
  tiers carry the money", the other means free.

### Changed

- **`overage_limit` is enforced**, by `fancy-features` 0.2.0. It is a **ceiling**
  on billable consumption past `included_quantity`; this package's job is
  unchanged -- it populates the field from the pivot.

  `test_the_overage_limit_is_carried_but_not_yet_enforced` existed to fail the
  day somebody implemented it. It did, and it is now the enforcement test.

- The `shared/money-minor-units` pin moved to `0.4.0` with the fixture cut. A
  pin that follows whatever is on disk asserts nothing, so it is moved by hand.

## [0.1.0] - unreleased

The first cut: the domain model, exact money, Stripe sync and checkout, and the
bridge into `fancy-features`.

### Added

- **`Catalog` / `create_catalog`** — the port of PHP `CatalogManager`. Stores,
  Stripe sync, checkout, and terse authoring helpers
  (`create_product`, `create_price`, `create_product_feature`, `attach_feature`)
  with ULIDs assigned automatically.
- **`fancy_catalog.money`** — money as integer minor units, and the reason this
  module exists: **neither twin owns this conversion**, so every consumer writes
  `int(price * 100)` in application code where nothing checks it.
  - `to_minor_units` goes through `decimal.Decimal` and **refuses a float**.
    `int(19.99 * 100)` is 1998 in every IEEE-754 language, and rounding instead
    of truncating only moves the bug: `8.615 * 1000` is `8614.999999999999`.
  - `format_minor_units` is the exact inverse, zero-padded, sign in front.
  - `line_total` is exact integer multiplication — trivial here, and the reason
    a Node implementation needs `BigInt` past 2^53.
  - `currency_exponent` reads the ISO-4217 exponent. A hard-coded 100 charges a
    JPY customer a hundred times the price and a KWD customer a tenth of it.
  - `MoneyPrecisionError` when an amount carries more precision than its
    currency has. It **raises rather than rounding**: only the caller knows
    whether the extra digit is a rounding question or a typo.
  - All of it pinned by the new shared `shared/money-minor-units` conformance
    suite (26 rows).
- **`StripeCatalogSync`** — create-or-update for products; archive-and-replace
  for prices, because Stripe prices are immutable. `transfer_lookup_key` on both
  the create and the metadata-only update paths.
- **`StripeCheckout`** — subscription and one-time sessions, with the PHP
  Cashier "owner" replaced by the Stripe customer id the host resolved.
- **Store protocols with in-memory defaults**, soft-delete aware, and with the
  schema's `UNIQUE(product_id, product_feature_id)` enforced so an in-memory
  test cannot pass on state a real database would reject.
- **`CATALOG_LIVE`** — the Live Contract, with a parity test that reads
  `LaravelCatalog\LiveContract` straight out of the PHP source.
- **`fancy_catalog.features`** — the catalog as a `FeatureSource`, behind the
  `features` extra.
- **Zero required runtime dependencies.** `stripe` is injected through a narrow
  protocol; the ULID generator is thirty lines of standard library.

### Changed relative to the twins

- **Structures are compared with SORTED keys** during price-change detection.
  Both twins compare tiers, `transform_quantity` and `custom_unit_amount` with
  `json_encode` / `JSON.stringify`, which is insertion-ordered — so the same
  tier list read back from Stripe with its keys in another order reads as a
  change, archives a working price and creates a duplicate.

  *What a consumer must do:* nothing. It only ever removes spurious
  replacements.

- **A null metadata value is dropped rather than stringified.** Stripe treats an
  empty-string metadata value as a deletion and `"None"` as a literal; neither
  is what a null field means.

- **The bridge IMPORTS the shared feature contract instead of mirroring it.**
  `@particle-academy/fancy-catalog/features` re-declares `FeatureGrant` and
  `FeatureSource` verbatim and relies on TypeScript's structural typing to keep
  the copy honest. Python has no cross-distribution equivalent, so there is one
  definition and `fancy-features` is a real extra.

  *What a consumer must do:* `pip install "fancy-catalog[features]"` if you use
  the bridge. Nothing if you do not — `fancy_catalog` never imports it.

### Notes for a consumer

- **Pass `stripe.StripeClient(key).v1`.** On stripe-python 15.x the bare
  `StripeClient.products` still works but emits a `DeprecationWarning` on every
  access, and a host running with warnings-as-errors would see a catalog sync
  crash. Verified against 15.5.1.
- **`overage_limit` is carried and not enforced**, here and in both twins. It
  reaches a `FeatureGrant` and no resolution path reads it. Pinned by a test so
  the day it is implemented, something says so.
