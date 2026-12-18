"""Describe changes in extracted content, never in markup or scripts."""

import re
from collections import Counter
from unicodedata import normalize

from app.schemas.observation import Item


def _clean(value: str | None) -> str:
    return normalize("NFC", " ".join((value or "").split()))


def _clip(value: str, focus: int = 0) -> str:
    start = max(0, min(focus - 55, len(value) - 160))
    return (
        ("…" if start else "")
        + value[start : start + 160]
        + ("…" if len(value) > start + 160 else "")
    )


def _revision(label: str, old: str, new: str) -> str:
    focus = next(
        (i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new))
    )
    return f"{label} · {_clip(old, focus)} → {_clip(new, focus)}"


def _lines(text: str) -> Counter:
    return Counter(
        s for line in re.split(r"\n|(?<=[.!?।])\s+", text) if (s := _clean(line))
    )


def _unique_fields(lines: Counter) -> dict[str, str]:
    keys = {}
    for line, count in lines.items():
        name, sep, _ = line.partition(" · ")
        if sep:
            keys[name] = line if name not in keys and count == 1 else ""
    return {key: line for key, line in keys.items() if line}


def describe(before: Item, after: Item, include_product: bool) -> list[str]:
    changes = []
    if _clean(before.title) != _clean(after.title):
        changes.append(
            _revision("Title updated", _clean(before.title), _clean(after.title))
        )
    if (
        include_product
        and before.value is not None
        and after.value is not None
        and (before.currency, before.value) != (after.currency, after.value)
    ):
        changes.append(
            _revision(
                "Price",
                f"{before.currency or ''} {before.value}".strip(),
                f"{after.currency or ''} {after.value}".strip(),
            )
        )
    if (
        include_product
        and before.in_stock is not None
        and after.in_stock is not None
        and before.in_stock != after.in_stock
    ):
        changes.append(
            "Availability · " + ("Back in stock" if after.in_stock else "Out of stock")
        )
    if before.page is not None and after.page is not None:
        if include_product:
            for label, a, b in (
                ("Price", before.value, after.value),
                ("Availability", before.in_stock, after.in_stock),
            ):
                if (a is None) != (b is None):
                    changes.append(
                        f"{label} no longer listed"
                        if b is None
                        else f"{label} now listed"
                    )
        for category in sorted(before.page.keys() | after.page.keys()):
            left, right = before.page.get(category, ()), after.page.get(category, ())
            if left == right:
                continue
            lost, found = Counter(left) - Counter(right), Counter(right) - Counter(left)
            if lost.total() == found.total() == 1:
                changes.append(_revision(category, next(iter(lost)), next(iter(found))))
            elif not lost and not found:
                changes.append(f"{category} order changed")
            else:
                for action, entries in (("added", found), ("removed", lost)):
                    if entries:
                        changes.append(
                            f"{category} {action} ({entries.total()}) · {_clip(next(iter(entries)))}"
                        )
    old, new = _clean(before.text), _clean(after.text)
    if old == new:
        return changes
    previous, current = _lines(before.text or ""), _lines(after.text or "")
    removed, added = previous - current, current - previous
    if not removed and not added:
        changes.append("Existing information was reordered.")
        return changes
    old_fields, new_fields = _unique_fields(previous), _unique_fields(current)
    for name, line in old_fields.items():
        updated = new_fields.get(name)
        if line in removed and updated in added:
            changes.append(
                _revision(
                    _clip(name), line.partition(" · ")[2], updated.partition(" · ")[2]
                )
            )
            del removed[line], added[updated]
            if len(changes) >= 6:
                break
    if (
        len(removed) == len(added) == 1
        and removed.total() == added.total() == 1
        and (
            (len(previous) == len(current) == 1 and " · " not in next(iter(removed)))
            or re.split(r" · |: | ", next(iter(removed)), 1)[0]
            == re.split(r" · |: | ", next(iter(added)), 1)[0]
        )
    ):
        changes.append(_revision("Updated", next(iter(removed)), next(iter(added))))
    else:
        for label, parts in (("Added", added), ("Removed", removed)):
            for i, part in enumerate(parts):
                if i == 3:
                    changes.append(f"{label} · {len(parts) - 3} more sections")
                    break
                changes.append(f"{label} · {_clip(part)}")
    return changes


def page_report(previous, item: Item | None, outcome, include_product: bool) -> dict:
    status = (
        {
            "match": "changed",
            "no_match": "unchanged",
            "baseline": "baseline",
            "unknown": "unknown",
        }[outcome.value]
        if outcome
        else "failed"
    )
    parts = []
    if item:
        page = item.page or {}
        for value in (
            item.title,
            next(iter(page.get("Description", ())), None),
            item.text,
        ):
            if value and _clip(_clean(value)) not in parts:
                parts.append(_clip(_clean(value)))
        for key in ("Link", "Image", "Media", "Control"):
            if key in page:
                parts.append(f"{key} count · {len(page[key])}")
        if include_product:
            if item.value is not None:
                parts.append(f"Price · {item.currency or ''} {item.value}")
            if item.in_stock is not None:
                parts.append("In stock" if item.in_stock else "Out of stock")
    return {
        "status": status,
        "summary": parts,
        "previous_at": previous.observed_at.isoformat() if previous else None,
        "changes": describe(previous.item, item, include_product)
        if previous and item and status == "changed"
        else [],
    }
