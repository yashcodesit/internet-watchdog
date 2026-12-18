"""Price samples stay separate per owner, product listing and currency."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.models import PriceSeries


def listing_key(offer):
    # Aggregator links rotate and can show the same product from different stores.
    identity = (
        offer["url"]
        if offer["direct"]
        else "\n".join(
            [
                "shopping",
                offer["store"].casefold(),
                offer.get("product_id") or offer["title"].casefold(),
            ]
        )
    )
    return sha256(identity.encode()).hexdigest()


def direct_offer(url, item):
    return dict(
        title=(item.title or url)[:180],
        url=url,
        store=urlsplit(url).hostname,
        direct=True,
        price=str(item.value),
    )


def record_price(db, owner, currency, offer, at=None):
    at = at or datetime.now(UTC)
    key = (owner, listing_key(offer), currency)
    fields = {k: offer[k] for k in ("title", "url", "store", "direct")}
    db.execute(
        insert(PriceSeries)
        .values(
            user_id=owner,
            listing=key[1],
            currency=currency,
            **fields,
            points=[],
            updated_at=at,
        )
        .on_conflict_do_nothing()
    )
    series = db.get(PriceSeries, key, with_for_update=True, populate_existing=True)
    stamp = at.astimezone(UTC).isoformat(timespec="microseconds")
    points = {p["at"]: p for p in series.points}
    points[stamp] = {"at": stamp, "price": offer["price"]}
    series.points = [points[t] for t in sorted(points)[-60:]]
    if at >= series.updated_at:
        series.updated_at = at
        for field, value in fields.items():
            setattr(series, field, value)
    return series.points


def ranked(rows, budget):
    def distance(row):
        price = Decimal(row["price"])
        return abs(price - budget), price

    ordered = sorted(rows, key=distance)
    # Keep both neighbours visible even when one side fills the page.
    selected = ordered[:10]
    stores = {o.get("store") for o in selected}
    for row in ordered[10:]:
        if row.get("store") not in stores and len(selected) < 20:
            selected.append(row)
            stores.add(row.get("store"))
    for side in (-1, 1):
        nearest = next(
            (o for o in ordered if (Decimal(o["price"]) - budget) * side > 0), None
        )
        if nearest and nearest not in selected:
            selected.append(nearest)
    return selected


def catalog(db, owner, query, fresh):
    # Lock multiple listings in stable order during concurrent shopping searches.
    found = {listing_key(o): o for o in reversed(ranked(fresh, query.budget))}
    for key in sorted(found):
        offer = found[key]
        offer["history"] = record_price(db, owner, query.currency, offer)

    if found:
        db.commit()
        return ranked(found.values(), query.budget)

    def tokens(text):
        return set(re.findall(r"[a-z]+|[0-9]+|[^\W\d_a-z]+", text.casefold()))

    terms = tokens(query.product)
    rows = db.scalars(
        select(PriceSeries)
        .where(PriceSeries.user_id == owner, PriceSeries.currency == query.currency)
        .order_by(PriceSeries.updated_at.desc())
        .limit(250)
    )
    for row in rows:
        if (
            (query.currency == "INR" and re.search(r"amazon|flipkart", row.store, re.I))
            or row.listing in found
            or not terms
            or not terms <= tokens(row.title + " " + row.store)
        ):
            continue
        found[row.listing] = dict(
            title=row.title,
            store=row.store,
            url=row.url,
            direct=row.direct,
            price=row.points[-1]["price"],
            history=row.points,
            saved=True,
        )
    db.commit()
    return ranked(found.values(), query.budget)
