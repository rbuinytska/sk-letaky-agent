"""Shared orchestration service for scraping, deduplication, DB persistence, and reporting."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re

import yaml

from src.adapters import KimbinoAdapter, KompasZliavAdapter, KrajAdapter, ZlacneneAdapter
from src.adapters.base import CachedHttpClient
from src.db import OfferDatabase
from src.matcher import compare_watchlist, load_watchlist
from src.models import Offer, RunSummary, StoreRunStatus
from src.normalizer import classify_category
from src.reporter import generate_reports


def load_stores_config(path: str | Path = "config/stores.yaml") -> dict:
    """Load store, loyalty card, and scraper configuration from YAML."""
    p = Path(path)
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def is_leaflet_thumb(url: str | None) -> bool:
    """Kimbino card pictures are thumbnails of a whole leaflet page, not product photos."""
    return bool(url) and "kimbicdn.com" in url


def _has_product_photo(o: Offer) -> bool:
    return bool(o.image_url) and not is_leaflet_thumb(o.image_url)


def dedupe_offers(offers: list[Offer]) -> list[Offer]:
    """Deduplicate offers across adapters, keeping the offer with richer metadata."""
    best_by_key: dict[tuple, Offer] = {}

    def _richness(o: Offer) -> tuple[int, int, int, int, int]:
        return (
            2 if _has_product_photo(o) else (1 if o.image_url else 0),
            1 if o.unit_price_eur is not None else 0,
            1 if o.loyalty_program is not None else 0,
            1 if o.valid_to is not None else 0,
            1 if o.price_regular_eur is not None else 0,
        )

    for offer in offers:
        key = (
            offer.store,
            offer.normalized_name,
            offer.effective_price_eur,
            offer.pack_value,
            offer.pack_unit,
        )
        existing = best_by_key.get(key)
        if existing is None or _richness(offer) > _richness(existing):
            best_by_key[key] = offer
    return list(best_by_key.values())


# Words that say nothing about which product it is; sharing only these must not link two offers.
_UNIT_STOPWORDS = {
    "cena", "druhy", "druhov", "druh", "rozne", "viac", "balenie", "balene", "baleny", "akcia",
    "supercena", "plus", "lidl", "tesco", "billa", "kaufland", "kraj", "volny", "volne", "volna",
    "predaj", "pultovy", "chladene", "chladeny", "chladena", "cerstve", "cerstvy", "cerstva",
    "kosti", "kusov", "vrstvovy", "vrstvove", "original", "classic", "klasik", "premium",
    "velkost", "mrazene", "mrazeny", "udeny", "udene", "kvalita",
}


def _ordered_tokens(norm_name: str) -> list[str]:
    return [tok for tok in re.findall(r"[a-z]{4,}", norm_name) if tok not in _UNIT_STOPWORDS]


def _meaningful_tokens(norm_name: str) -> set[str]:
    return set(_ordered_tokens(norm_name))


def enrich_missing_images(offers: list[Offer]) -> list[Offer]:
    """Give offers without a product photo one borrowed from the same product in the same store.

    An offer whose only picture is a Kimbino leaflet thumbnail keeps it when nothing better matches.
    """
    donors = [o for o in offers if _has_product_photo(o)]
    if not donors:
        return offers

    by_store: dict[str, list[tuple[Offer, set[str]]]] = {}
    for o in donors:
        by_store.setdefault(o.store, []).append((o, _meaningful_tokens(o.normalized_name)))

    enriched: list[Offer] = []
    for o in offers:
        if _has_product_photo(o):
            enriched.append(o)
            continue

        candidates = by_store.get(o.store, [])
        ordered = _ordered_tokens(o.normalized_name)
        o_tokens = set(ordered)
        # The first meaningful word is usually the brand or the product itself ("ariel", "banany").
        head = ordered[0] if ordered else None
        best_url: str | None = None
        best_score = 0.0

        if o_tokens and candidates:
            for cand, c_tokens in candidates:
                if not c_tokens:
                    continue
                shared = len(o_tokens & c_tokens)
                if shared == 0:
                    continue
                head_match = head in c_tokens
                price_close = abs(o.effective_price_eur - cand.effective_price_eur) <= 0.05
                jaccard = shared / len(o_tokens | c_tokens)
                if price_close and head_match:
                    score = 2.0 + jaccard
                elif head_match and (shared >= 2 or jaccard >= 0.4):
                    score = 1.0 + jaccard
                elif shared >= 3 and jaccard >= 0.5:
                    score = jaccard
                else:
                    continue
                if score > best_score:
                    best_score = score
                    best_url = cand.image_url

        enriched.append(o.model_copy(update={"image_url": best_url}) if best_url else o)

    return enriched


def run_scrape_pipeline(
    use_cache: bool = True,
    max_pages_override: int | None = None,
    db_path: str | Path = "data/letaky.db",
    stores_cfg_path: str | Path = "config/stores.yaml",
    watchlist_path: str | Path = "config/watchlist.yaml",
    generate_static_reports: bool = True,
    reports_dir: str | Path = "reports",
    static_bundle_path: str | Path | None = "web/data/latest.json",
) -> tuple[RunSummary, list[Offer], Path | None, Path | None]:
    """Run all source adapters, deduplicate, persist to SQLite, and optionally generate reports."""
    stores_cfg = load_stores_config(stores_cfg_path)
    enabled_stores = set(stores_cfg.get("enabled_stores", ["lidl", "kaufland", "tesco", "billa", "kraj"]))
    owned_cards = set(stores_cfg.get("owned_loyalty_cards", []))
    zlacnene_pages = max_pages_override or int(stores_cfg.get("zlacnene_max_pages", 5))
    cache_ttl = int(stores_cfg.get("cache_ttl_hours", 12))

    watchlist = load_watchlist(watchlist_path)
    query_slugs = list(dict.fromkeys(slug for item in watchlist for slug in item.query_slugs))

    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    run_id = datetime.now().strftime("run_%Y%m%d_%H%M%S")

    adapters = [
        KimbinoAdapter(),
        KompasZliavAdapter(),
        ZlacneneAdapter(max_pages=zlacnene_pages),
        KrajAdapter(),
    ]

    all_offers: list[Offer] = []
    adapter_warnings: dict[str, list[str]] = {}
    adapter_errors: dict[str, str] = {}
    per_store_source_counts: dict[str, dict[str, int]] = {s: {} for s in enabled_stores}

    with CachedHttpClient(ttl_hours=cache_ttl, use_cache=use_cache) as client:
        for adapter in adapters:
            try:
                offers, warns = adapter.fetch_offers(
                    client=client,
                    enabled_stores=enabled_stores,
                    owned_loyalty_cards=owned_cards,
                    query_slugs=query_slugs,
                )
                all_offers.extend(offers)
                if warns:
                    adapter_warnings[adapter.name] = warns
                for o in offers:
                    per_store_source_counts.setdefault(o.store, {})
                    per_store_source_counts[o.store][adapter.name] = (
                        per_store_source_counts[o.store].get(adapter.name, 0) + 1
                    )
            except Exception as exc:
                adapter_errors[adapter.name] = str(exc)

    deduped = enrich_missing_images(dedupe_offers(all_offers))

    store_statuses: list[StoreRunStatus] = []
    for st in sorted(enabled_stores):
        st_offers = [o for o in deduped if o.store == st]
        src_counts = per_store_source_counts.get(st, {})
        src_desc = ", ".join(f"{k}:{v}" for k, v in sorted(src_counts.items())) or "none"
        warns: list[str] = []
        for w_list in adapter_warnings.values():
            warns.extend(w for w in w_list if st in w.lower())
        if adapter_errors and not st_offers:
            warns.extend(f"{k}: {v}" for k, v in adapter_errors.items())
        status = "ok" if st_offers else "failed"
        store_statuses.append(
            StoreRunStatus(
                store=st,
                adapter=src_desc,
                status=status,
                offers_count=len(st_offers),
                error=None if st_offers else "No offers parsed",
                warnings=warns,
            )
        )

    finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    summary = RunSummary(
        run_id=run_id,
        started_at=started_at,
        finished_at=finished_at,
        total_offers=len(deduped),
        store_statuses=store_statuses,
    )

    with OfferDatabase(db_path) as db:
        db.save_run(summary, deduped)

    md_path: Path | None = None
    html_path: Path | None = None
    if generate_static_reports:
        comparisons, plan = compare_watchlist(deduped, watchlist)
        md_path, html_path = generate_reports(summary, comparisons, plan, deduped, output_dir=reports_dir)

    if static_bundle_path is not None:
        export_static_bundle(
            db_path=db_path,
            stores_cfg_path=stores_cfg_path,
            watchlist_path=watchlist_path,
            out_path=static_bundle_path,
        )

    return summary, deduped, md_path, html_path


def export_static_bundle(
    db_path: str | Path = "data/letaky.db",
    stores_cfg_path: str | Path = "config/stores.yaml",
    watchlist_path: str | Path = "config/watchlist.yaml",
    out_path: str | Path = "web/data/latest.json",
) -> Path:
    """Export latest DB run, watchlist, and offers into a static JSON bundle for the hosted PWA."""
    stores_cfg = load_stores_config(stores_cfg_path)
    default_stores = list(stores_cfg.get("enabled_stores", ["lidl", "kaufland", "tesco", "billa", "kraj"]))
    default_cards = list(
        stores_cfg.get("owned_loyalty_cards", ["Lidl Plus", "Kaufland Card", "Clubcard", "Billa Bonus", "Karta KRAJ"])
    )
    watchlist = load_watchlist(watchlist_path) if Path(watchlist_path).exists() else []

    with OfferDatabase(db_path) as db:
        latest = db.get_latest_run()

    run_dict = None
    offers_list: list[dict] = []
    if latest:
        summary, offers = latest
        run_dict = summary.model_dump()
        for o in offers:
            d = o.model_dump()
            d["category"] = o.category or classify_category(o.normalized_name)
            discount_pct = None
            if o.price_regular_eur and o.price_regular_eur > o.effective_price_eur:
                discount_pct = round(
                    (o.price_regular_eur - o.effective_price_eur) / o.price_regular_eur * 100
                )
            d["discount_pct"] = discount_pct
            offers_list.append(d)

    bundle = {
        "run": run_dict,
        "defaults": {
            "enabled_stores": default_stores,
            "owned_loyalty_cards": default_cards,
        },
        "watchlist": [
            {
                "id": it.id,
                "name_ru": it.name_ru,
                "include_keywords": list(it.include_keywords),
                "exclude_keywords": list(it.exclude_keywords),
                "preferred_unit": it.preferred_unit,
                "query_slugs": list(it.query_slugs),
            }
            for it in watchlist
        ],
        "offers": offers_list,
    }

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return dest
