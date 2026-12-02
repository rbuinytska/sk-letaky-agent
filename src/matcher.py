"""Watchlist matcher and cross-store price comparison engine."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

import yaml

from src.models import Offer
from src.normalizer import strip_diacritics


@dataclass(frozen=True)
class WatchlistItem:
    id: str
    name_ru: str
    include_keywords: list[str]
    exclude_keywords: list[str]
    preferred_unit: str = "kg"
    query_slugs: list[str] = field(default_factory=list)


@dataclass
class RankedMatch:
    offer: Offer
    sort_price: float
    is_preferred_unit: bool


@dataclass
class WatchlistComparison:
    item: WatchlistItem
    best: RankedMatch | None
    runner_up: RankedMatch | None
    all_matches: list[RankedMatch] = field(default_factory=list)


@dataclass
class BasketPlan:
    items_covered: int
    total_items: int
    single_store_totals: dict[str, tuple[int, float]]  # store -> (covered_count, sum)
    best_two_stores: tuple[tuple[str, str], int, float] | None  # ((s1, s2), covered, sum)


def load_watchlist(path: str | Path = "config/watchlist.yaml") -> list[WatchlistItem]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    items: list[WatchlistItem] = []
    for raw in data.get("items", []):
        items.append(
            WatchlistItem(
                id=raw["id"],
                name_ru=raw["name_ru"],
                include_keywords=[strip_diacritics(k) for k in raw.get("include_keywords", [])],
                exclude_keywords=[strip_diacritics(k) for k in raw.get("exclude_keywords", [])],
                preferred_unit=raw.get("preferred_unit", "kg"),
                query_slugs=list(raw.get("query_slugs", [])),
            )
        )
    return items


def save_watchlist(items: list[WatchlistItem], path: str | Path = "config/watchlist.yaml") -> None:
    """Persist watchlist items back to YAML while preserving UTF-8 characters."""
    payload = {
        "items": [
            {
                "id": it.id,
                "name_ru": it.name_ru,
                "query_slugs": list(it.query_slugs),
                "include_keywords": list(it.include_keywords),
                "exclude_keywords": list(it.exclude_keywords),
                "preferred_unit": it.preferred_unit,
            }
            for it in items
        ]
    }
    Path(path).write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _contains_phrase(haystack: str, phrase: str, *, full_word: bool = False) -> bool:
    """Match phrase at word start boundary (and optionally word end boundary)."""
    escaped = re.escape(phrase)
    if full_word:
        return bool(re.search(rf"(?:^|[\s,./(-]){escaped}(?:$|[\s,./)%-])", haystack))
    return bool(re.search(rf"(?:^|[\s,./(-]){escaped}", haystack))


def matches_item(offer: Offer, item: WatchlistItem) -> bool:
    """Return True if offer matches any include keyword and no exclude keyword."""
    text = re.sub(r"\s+", " ", re.sub(r'[,;:()"]+', " ", offer.normalized_name)).strip()
    if any(_contains_phrase(text, ex, full_word=False) for ex in item.exclude_keywords):
        return False
    return any(_contains_phrase(text, inc, full_word=True) for inc in item.include_keywords)


def _rank_key(offer: Offer, preferred_unit: str) -> tuple[int, int, float]:
    """Sort key: prefer unit-matched offers, then unit_price, then effective_price."""
    has_preferred_unit = offer.unit_price_eur is not None and offer.unit_price_base == preferred_unit
    if has_preferred_unit:
        return (0, 0 if not offer.unit_price_mismatch else 1, float(offer.unit_price_eur or offer.effective_price_eur))
    if offer.unit_price_eur is not None:
        return (1, 0 if not offer.unit_price_mismatch else 1, float(offer.unit_price_eur))
    return (2, 0, float(offer.effective_price_eur))


def compare_watchlist(
    offers: list[Offer], watchlist: list[WatchlistItem]
) -> tuple[list[WatchlistComparison], BasketPlan]:
    """Match all offers against the watchlist and compute best stores and basket totals."""
    comparisons: list[WatchlistComparison] = []
    all_stores = sorted({o.store for o in offers})

    for item in watchlist:
        matched = [o for o in offers if matches_item(o, item)]
        matched.sort(key=lambda o: _rank_key(o, item.preferred_unit))

        ranked = [
            RankedMatch(
                offer=o,
                sort_price=(
                    float(o.unit_price_eur)
                    if (o.unit_price_eur is not None and o.unit_price_base == item.preferred_unit)
                    else float(o.effective_price_eur)
                ),
                is_preferred_unit=(o.unit_price_eur is not None and o.unit_price_base == item.preferred_unit),
            )
            for o in matched
        ]

        best = ranked[0] if ranked else None
        # Runner-up should ideally be from a different store so comparison is useful
        runner_up = next((r for r in ranked[1:] if best and r.offer.store != best.offer.store), None)
        if runner_up is None and len(ranked) > 1:
            runner_up = ranked[1]

        comparisons.append(
            WatchlistComparison(
                item=item,
                best=best,
                runner_up=runner_up,
                all_matches=ranked,
            )
        )

    # Single-store and 2-store basket comparison (based on 1 unit/pack effective_price or preferred unit price)
    single_totals: dict[str, tuple[int, float]] = {}
    per_item_store_min: list[dict[str, float]] = []

    for comp in comparisons:
        store_min: dict[str, float] = {}
        for r in comp.all_matches:
            st = r.offer.store
            price = r.sort_price
            if st not in store_min or price < store_min[st]:
                store_min[st] = price
        per_item_store_min.append(store_min)

    for st in all_stores:
        covered = sum(1 for m in per_item_store_min if st in m)
        total = round(sum(m[st] for m in per_item_store_min if st in m), 2)
        single_totals[st] = (covered, total)

    best_two: tuple[tuple[str, str], int, float] | None = None
    if len(all_stores) >= 2:
        for s1, s2 in combinations(all_stores, 2):
            covered = 0
            total = 0.0
            for m in per_item_store_min:
                opts = [m[s] for s in (s1, s2) if s in m]
                if opts:
                    covered += 1
                    total += min(opts)
            total = round(total, 2)
            if best_two is None or (covered > best_two[1]) or (covered == best_two[1] and total < best_two[2]):
                best_two = ((s1, s2), covered, total)

    items_covered = sum(1 for c in comparisons if c.best is not None)
    plan = BasketPlan(
        items_covered=items_covered,
        total_items=len(watchlist),
        single_store_totals=single_totals,
        best_two_stores=best_two,
    )
    return comparisons, plan
