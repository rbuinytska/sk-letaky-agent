"""Unit tests for watchlist matching and exclusions."""

from src.matcher import WatchlistItem, compare_watchlist, matches_item
from src.models import Offer


def _make_offer(store: str, raw_name: str, eff: float, unit_price: float | None, unit_base: str | None) -> Offer:
    from src.normalizer import strip_diacritics

    return Offer(
        store=store,
        source_name="test",
        source_url="https://example.com",
        raw_name=raw_name,
        normalized_name=strip_diacritics(raw_name),
        effective_price_eur=eff,
        unit_price_eur=unit_price,
        unit_price_base=unit_base,
        fetched_at="2026-12-02T15:00:00",
    )


def test_exclude_false_positives() -> None:
    maslo_item = WatchlistItem(
        id="maslo",
        name_ru="Сливочное масло",
        include_keywords=["maslo"],
        exclude_keywords=["arasidove", "telove", "pomazankove"],
        preferred_unit="kg",
    )
    good = _make_offer("lidl", "Pilos Maslo 82% 250 g", 1.99, 7.96, "kg")
    peanut = _make_offer("tesco", "Arašidové maslo jemné 350 g", 2.49, 7.11, "kg")
    body = _make_offer("billa", "Telové maslo kokosové 200 ml", 3.99, 19.95, "l")
    beans = _make_offer("kaufland", "Giana Fazuľa, maslová biela 400/240 g", 0.59, 2.46, "kg")

    assert matches_item(good, maslo_item) is True
    assert matches_item(peanut, maslo_item) is False
    assert matches_item(body, maslo_item) is False
    assert matches_item(beans, maslo_item) is False


def test_compare_watchlist_ranks_by_unit_price() -> None:
    chicken = WatchlistItem(
        id="kuracie",
        name_ru="Куриная грудка",
        include_keywords=["kuracie prsia"],
        exclude_keywords=["pasteta"],
        preferred_unit="kg",
    )
    offers = [
        _make_offer("billa", "Kuracie prsia 500 g", 3.49, 6.98, "kg"),
        _make_offer("tesco", "Kuracie prsia chladené 1 kg", 5.49, 5.49, "kg"),
        _make_offer("lidl", "Kuracia paštéta 100 g", 0.79, 7.90, "kg"),
    ]
    comps, plan = compare_watchlist(offers, [chicken])
    assert len(comps) == 1
    assert comps[0].best is not None
    assert comps[0].best.offer.store == "tesco"
    assert comps[0].best.sort_price == 5.49
    assert comps[0].runner_up is not None
    assert comps[0].runner_up.offer.store == "billa"
    assert plan.items_covered == 1


def test_matches_item_ignores_commas() -> None:
    yogurt = WatchlistItem(
        id="biely_jogurt",
        name_ru="Biely jogurt",
        include_keywords=["biely jogurt", "jogurt biely"],
        exclude_keywords=["jahod", "ovocn"],
        preferred_unit="kg",
    )
    offer = _make_offer("billa", "Bohemilk Opočenský jogurt, biely, 150 g", 0.59, 3.93, "kg")
    assert matches_item(offer, yogurt) is True
