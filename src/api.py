"""FastAPI backend and PWA static server for SK Letaky Price Comparison Agent."""

from __future__ import annotations

import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.db import OfferDatabase
from src.matcher import (
    WatchlistComparison,
    WatchlistItem,
    compare_watchlist,
    load_watchlist,
    save_watchlist,
)
from src.models import Offer, RunSummary
from src.normalizer import classify_category, expand_ru_to_sk_query, strip_diacritics
from src.service import load_stores_config, run_scrape_pipeline


class SettingsUpdate(BaseModel):
    enabled_stores: list[str] | None = None
    owned_loyalty_cards: list[str] | None = None
    basket_selected: list[str] | None = None
    shopping_checked: dict[str, bool] | None = None
    price_targets: dict[str, float | None] | None = None


class WatchlistCreate(BaseModel):
    name_ru: str = Field(min_length=1, max_length=120)
    include_keywords: list[str] = Field(min_length=1)
    exclude_keywords: list[str] = Field(default_factory=list)
    preferred_unit: Literal["kg", "l", "ks"] = "kg"
    query_slugs: list[str] = Field(default_factory=list)


def _slugify_id(text: str) -> str:
    norm = strip_diacritics(text)
    slug = re.sub(r"[^a-z0-9]+", "_", norm).strip("_")
    return slug or f"item_{int(datetime.now().timestamp())}"


def _adjust_offer_for_cards(offer: Offer, owned_cards: set[str]) -> tuple[Offer, bool]:
    """Adjust offer effective/unit price if user does not own the required loyalty card."""
    if offer.price_loyalty_eur is None or not offer.loyalty_program:
        return offer, False
    if offer.loyalty_program in owned_cards:
        return offer, False

    fallback_price = offer.price_promo_eur or offer.price_regular_eur
    if fallback_price is None:
        return offer, True

    new_unit = offer.unit_price_eur
    if offer.unit_price_eur and offer.effective_price_eur > 0:
        ratio = fallback_price / offer.effective_price_eur
        new_unit = round(offer.unit_price_eur * ratio, 2)

    adjusted = offer.model_copy(
        update={
            "effective_price_eur": round(fallback_price, 2),
            "unit_price_eur": new_unit,
        }
    )
    return adjusted, False


def _serialize_offer(offer: Offer, card_missing: bool = False) -> dict[str, Any]:
    data = offer.model_dump()
    data["category"] = offer.category or classify_category(offer.normalized_name)
    data["card_missing"] = card_missing
    discount_pct = None
    if offer.price_regular_eur and offer.price_regular_eur > offer.effective_price_eur:
        discount_pct = round(
            (offer.price_regular_eur - offer.effective_price_eur) / offer.price_regular_eur * 100
        )
    data["discount_pct"] = discount_pct
    return data


def _is_active_today(offer: Offer, today_iso: str) -> bool:
    if not offer.valid_from and not offer.valid_to:
        return True
    if offer.valid_from and today_iso < offer.valid_from:
        return False
    if offer.valid_to and today_iso > offer.valid_to:
        return False
    return True


def create_app(
    db_path: str | Path = "data/letaky.db",
    stores_cfg_path: str | Path = "config/stores.yaml",
    watchlist_path: str | Path = "config/watchlist.yaml",
    web_dir: str | Path = "web",
) -> FastAPI:
    app = FastAPI(title="SK Letaky PWA API", version="0.2.0")

    db_file = Path(db_path)
    stores_file = Path(stores_cfg_path)
    watchlist_file = Path(watchlist_path)
    web_path = Path(web_dir)

    refresh_lock = threading.Lock()
    refresh_state: dict[str, Any] = {
        "status": "idle",
        "started_at": None,
        "last_finished_at": None,
        "last_error": None,
        "offers_count": 0,
    }

    def _get_defaults() -> tuple[list[str], list[str]]:
        cfg = load_stores_config(stores_file)
        return (
            list(cfg.get("enabled_stores", ["lidl", "kaufland", "tesco", "billa", "kraj"])),
            list(cfg.get("owned_loyalty_cards", ["Lidl Plus", "Kaufland Card", "Clubcard", "Billa Bonus", "Karta KRAJ"])),
        )

    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        with OfferDatabase(db_file) as db:
            latest = db.get_latest_run()
        if not latest:
            return {"status": "ok", "latest_run_id": None, "total_offers": 0}
        summary, _ = latest
        return {
            "status": "ok",
            "latest_run_id": summary.run_id,
            "total_offers": summary.total_offers,
        }

    @app.get("/api/dashboard")
    def api_dashboard() -> dict[str, Any]:
        default_stores, default_cards = _get_defaults()
        watchlist = load_watchlist(watchlist_file) if watchlist_file.exists() else []

        with OfferDatabase(db_file) as db:
            latest = db.get_latest_run()
            settings = db.get_all_user_settings(default_stores, default_cards)

        if settings["basket_selected"] is None:
            settings["basket_selected"] = [it.id for it in watchlist]

        if not latest:
            return {
                "run": None,
                "settings": settings,
                "watchlist": [],
                "basket_plan": {
                    "items_covered": 0,
                    "total_items": len(settings["basket_selected"]),
                    "single_store_totals": {},
                    "best_two_stores": None,
                },
                "store_shopping_lists": {"optimal_two": {}, "all_stores": {}},
                "top_discounts": [],
            }

        summary, raw_offers = latest
        enabled_set = set(settings["enabled_stores"])
        owned_cards = set(settings["owned_loyalty_cards"])
        basket_set = set(settings["basket_selected"])
        targets: dict[str, float | None] = settings.get("price_targets", {})

        adjusted_offers: list[Offer] = []
        missing_card_flags: dict[tuple[str, str, float], bool] = {}
        for o in raw_offers:
            if o.store not in enabled_set:
                continue
            adj, missing = _adjust_offer_for_cards(o, owned_cards)
            adjusted_offers.append(adj)
            if missing:
                missing_card_flags[(adj.store, adj.normalized_name, adj.effective_price_eur)] = True

        all_comps, _ = compare_watchlist(adjusted_offers, watchlist)
        active_watchlist = [it for it in watchlist if it.id in basket_set] or watchlist
        basket_comps, basket_plan = compare_watchlist(adjusted_offers, active_watchlist)

        # Sort matches inside each comparison so card-eligible offers rank before missing-card ones
        watchlist_payload: list[dict[str, Any]] = []
        comp_by_id: dict[str, WatchlistComparison] = {}

        for comp in all_comps:
            comp.all_matches.sort(
                key=lambda r: (
                    1
                    if missing_card_flags.get(
                        (r.offer.store, r.offer.normalized_name, r.offer.effective_price_eur), False
                    )
                    else 0,
                    0 if r.is_preferred_unit else 1,
                    r.sort_price,
                )
            )
            comp.best = comp.all_matches[0] if comp.all_matches else None
            comp.runner_up = (
                next((r for r in comp.all_matches[1:] if comp.best and r.offer.store != comp.best.offer.store), None)
                or (comp.all_matches[1] if len(comp.all_matches) > 1 else None)
            )
            comp_by_id[comp.item.id] = comp

            target_val = targets.get(comp.item.id)
            best_dict = None
            target_hit = False
            if comp.best:
                b = comp.best.offer
                b_missing = missing_card_flags.get((b.store, b.normalized_name, b.effective_price_eur), False)
                best_dict = _serialize_offer(b, card_missing=b_missing)
                best_dict["sort_price"] = comp.best.sort_price
                best_dict["is_preferred_unit"] = comp.best.is_preferred_unit
                if not best_dict.get("image_url"):
                    same_store_img = next(
                        (m.offer.image_url for m in comp.all_matches if m.offer.image_url and m.offer.store == b.store),
                        None,
                    )
                    any_img = next((m.offer.image_url for m in comp.all_matches if m.offer.image_url), None)
                    best_dict["image_url"] = same_store_img or any_img
                if target_val is not None and comp.best.sort_price <= float(target_val):
                    target_hit = True

            runner_dict = None
            if comp.runner_up:
                ru = comp.runner_up.offer
                ru_missing = missing_card_flags.get((ru.store, ru.normalized_name, ru.effective_price_eur), False)
                runner_dict = _serialize_offer(ru, card_missing=ru_missing)
                runner_dict["sort_price"] = comp.runner_up.sort_price

            matches_list = []
            for rm in comp.all_matches[:12]:
                mo = rm.offer
                m_missing = missing_card_flags.get((mo.store, mo.normalized_name, mo.effective_price_eur), False)
                md = _serialize_offer(mo, card_missing=m_missing)
                md["sort_price"] = rm.sort_price
                matches_list.append(md)

            watchlist_payload.append(
                {
                    "id": comp.item.id,
                    "name_ru": comp.item.name_ru,
                    "preferred_unit": comp.item.preferred_unit,
                    "in_basket": comp.item.id in basket_set,
                    "target_price": target_val,
                    "target_hit": target_hit,
                    "best": best_dict,
                    "runner_up": runner_dict,
                    "matches": matches_list,
                }
            )

        # Build "I'm in the store" shopping lists
        optimal_two_stores = list(basket_plan.best_two_stores[0]) if basket_plan.best_two_stores else []
        optimal_two_grouped: dict[str, list[dict[str, Any]]] = {s: [] for s in optimal_two_stores}
        if not optimal_two_stores and enabled_set:
            optimal_two_grouped = {s: [] for s in sorted(enabled_set)}

        for comp in basket_comps:
            c = comp_by_id.get(comp.item.id)
            if not c or not c.all_matches:
                continue
            # Pick best offer within optimal 2 stores if available, else overall best
            chosen = None
            if optimal_two_stores:
                chosen = next((m for m in c.all_matches if m.offer.store in optimal_two_stores), None)
            if chosen is None:
                chosen = c.best
            if chosen:
                st = chosen.offer.store
                serialized_chosen = _serialize_offer(
                    chosen.offer,
                    card_missing=missing_card_flags.get(
                        (chosen.offer.store, chosen.offer.normalized_name, chosen.offer.effective_price_eur),
                        False,
                    ),
                )
                if not serialized_chosen.get("image_url"):
                    serialized_chosen["image_url"] = (
                        next((m.offer.image_url for m in c.all_matches if m.offer.image_url and m.offer.store == st), None)
                        or next((m.offer.image_url for m in c.all_matches if m.offer.image_url), None)
                    )
                optimal_two_grouped.setdefault(st, []).append(
                    {
                        "item_id": comp.item.id,
                        "name_ru": comp.item.name_ru,
                        "offer": serialized_chosen,
                        "sort_price": chosen.sort_price,
                    }
                )

        # Remove empty store buckets if none assigned
        optimal_two_grouped = {k: v for k, v in optimal_two_grouped.items() if v}

        discounted = [
            o for o in adjusted_offers if o.price_regular_eur and o.price_regular_eur > o.effective_price_eur
        ]
        discounted.sort(
            key=lambda o: (o.price_regular_eur - o.effective_price_eur) / o.price_regular_eur,
            reverse=True,
        )

        return {
            "run": summary.model_dump(),
            "settings": settings,
            "watchlist": watchlist_payload,
            "basket_plan": {
                "items_covered": basket_plan.items_covered,
                "total_items": basket_plan.total_items,
                "single_store_totals": {
                    k: {"covered": v[0], "total": v[1]}
                    for k, v in basket_plan.single_store_totals.items()
                },
                "best_two_stores": (
                    {
                        "stores": list(basket_plan.best_two_stores[0]),
                        "covered": basket_plan.best_two_stores[1],
                        "total": basket_plan.best_two_stores[2],
                    }
                    if basket_plan.best_two_stores
                    else None
                ),
            },
            "store_shopping_lists": {
                "optimal_two": optimal_two_grouped,
            },
            "top_discounts": [_serialize_offer(o) for o in discounted[:20]],
        }

    @app.get("/api/offers")
    def api_offers(
        q: str = "",
        store: str = "",
        category: str = "",
        only_active: bool = False,
        only_discounted: bool = False,
        only_loyalty: bool = False,
        max_price: float | None = Query(default=None, gt=0),
        sort: Literal["unit_price", "price", "discount"] = "unit_price",
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        default_stores, default_cards = _get_defaults()
        with OfferDatabase(db_file) as db:
            latest = db.get_latest_run()
            settings = db.get_all_user_settings(default_stores, default_cards)

        if not latest:
            return {"count": 0, "items": []}

        _, raw_offers = latest
        enabled_set = set(settings["enabled_stores"])
        owned_cards = set(settings["owned_loyalty_cards"])
        search_terms = expand_ru_to_sk_query(q)
        today_iso = date.today().isoformat()

        filtered: list[tuple[Offer, bool]] = []
        for o in raw_offers:
            if store and o.store != store:
                continue
            if not store and o.store not in enabled_set:
                continue
            offer_cat = o.category or classify_category(o.normalized_name)
            if category and offer_cat != category:
                continue
            if search_terms and not any(term in o.normalized_name for term in search_terms):
                continue
            if only_active and not _is_active_today(o, today_iso):
                continue
            if only_loyalty and not o.loyalty_program:
                continue
            adj, missing = _adjust_offer_for_cards(o, owned_cards)
            if only_discounted and not (adj.price_regular_eur and adj.price_regular_eur > adj.effective_price_eur):
                continue
            if max_price is not None and adj.effective_price_eur > max_price:
                continue
            filtered.append((adj, missing))

        if sort == "unit_price":
            filtered.sort(
                key=lambda pair: (
                    0 if pair[0].unit_price_eur is not None else 1,
                    float(pair[0].unit_price_eur or pair[0].effective_price_eur),
                )
            )
        elif sort == "price":
            filtered.sort(key=lambda pair: float(pair[0].effective_price_eur))
        elif sort == "discount":
            def _disc_key(pair: tuple[Offer, bool]) -> float:
                o = pair[0]
                if o.price_regular_eur and o.price_regular_eur > o.effective_price_eur:
                    return -((o.price_regular_eur - o.effective_price_eur) / o.price_regular_eur)
                return 0.0
            filtered.sort(key=_disc_key)

        items = [_serialize_offer(o, card_missing=m) for o, m in filtered[:limit]]
        return {"count": len(filtered), "items": items}

    @app.put("/api/settings")
    def api_update_settings(payload: SettingsUpdate) -> dict[str, Any]:
        default_stores, default_cards = _get_defaults()
        with OfferDatabase(db_file) as db:
            if payload.enabled_stores is not None:
                db.set_user_state("enabled_stores", payload.enabled_stores)
            if payload.owned_loyalty_cards is not None:
                db.set_user_state("owned_loyalty_cards", payload.owned_loyalty_cards)
            if payload.basket_selected is not None:
                db.set_user_state("basket_selected", payload.basket_selected)
            if payload.shopping_checked is not None:
                db.set_user_state("shopping_checked", payload.shopping_checked)
            if payload.price_targets is not None:
                clean_targets = {
                    k: (round(float(v), 2) if v is not None and v > 0 else None)
                    for k, v in payload.price_targets.items()
                }
                db.set_user_state("price_targets", clean_targets)
            return db.get_all_user_settings(default_stores, default_cards)

    @app.post("/api/watchlist", status_code=201)
    def api_add_watchlist(payload: WatchlistCreate) -> dict[str, Any]:
        items = load_watchlist(watchlist_file) if watchlist_file.exists() else []
        existing_ids = {it.id for it in items}
        base_id = _slugify_id(payload.name_ru)
        new_id = base_id
        suffix = 2
        while new_id in existing_ids:
            new_id = f"{base_id}_{suffix}"
            suffix += 1

        include_kw = [strip_diacritics(k) for k in payload.include_keywords if k.strip()]
        if not include_kw:
            raise HTTPException(status_code=400, detail="At least one non-empty keyword is required")
        exclude_kw = [strip_diacritics(k) for k in payload.exclude_keywords if k.strip()]
        slugs = [strip_diacritics(s).replace(" ", "-") for s in payload.query_slugs if s.strip()]
        if not slugs:
            slugs = [include_kw[0].replace(" ", "-")]

        new_item = WatchlistItem(
            id=new_id,
            name_ru=payload.name_ru.strip(),
            include_keywords=include_kw,
            exclude_keywords=exclude_kw,
            preferred_unit=payload.preferred_unit,
            query_slugs=slugs,
        )
        items.append(new_item)
        save_watchlist(items, watchlist_file)

        # Also automatically include the newly created item in user's active basket if basket_selected exists
        with OfferDatabase(db_file) as db:
            selected = db.get_user_state("basket_selected", None)
            if isinstance(selected, list) and new_id not in selected:
                selected.append(new_id)
                db.set_user_state("basket_selected", selected)

        return {
            "id": new_item.id,
            "name_ru": new_item.name_ru,
            "include_keywords": new_item.include_keywords,
            "exclude_keywords": new_item.exclude_keywords,
            "preferred_unit": new_item.preferred_unit,
            "query_slugs": new_item.query_slugs,
        }

    @app.delete("/api/watchlist/{item_id}")
    def api_delete_watchlist(item_id: str) -> dict[str, Any]:
        items = load_watchlist(watchlist_file) if watchlist_file.exists() else []
        remaining = [it for it in items if it.id != item_id]
        if len(remaining) == len(items):
            raise HTTPException(status_code=404, detail=f"Watchlist item '{item_id}' not found")
        save_watchlist(remaining, watchlist_file)
        with OfferDatabase(db_file) as db:
            selected = db.get_user_state("basket_selected", None)
            if isinstance(selected, list) and item_id in selected:
                db.set_user_state("basket_selected", [x for x in selected if x != item_id])
        return {"deleted": item_id}

    def _run_refresh_worker() -> None:
        try:
            summary, _, _, _ = run_scrape_pipeline(
                use_cache=False,
                db_path=db_file,
                stores_cfg_path=stores_file,
                watchlist_path=watchlist_file,
                generate_static_reports=True,
                static_bundle_path=web_path / "data" / "latest.json",
            )
            with refresh_lock:
                refresh_state["status"] = "done"
                refresh_state["last_finished_at"] = summary.finished_at
                refresh_state["last_error"] = None
                refresh_state["offers_count"] = summary.total_offers
        except Exception as exc:
            with refresh_lock:
                refresh_state["status"] = "error"
                refresh_state["last_finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                refresh_state["last_error"] = str(exc)

    @app.post("/api/refresh", status_code=202)
    def api_refresh() -> dict[str, Any]:
        with refresh_lock:
            if refresh_state["status"] == "running":
                return dict(refresh_state)
            refresh_state["status"] = "running"
            refresh_state["started_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            refresh_state["last_error"] = None
            t = threading.Thread(target=_run_refresh_worker, daemon=True)
            t.start()
            return dict(refresh_state)

    @app.get("/api/refresh/status")
    def api_refresh_status() -> dict[str, Any]:
        with refresh_lock:
            return dict(refresh_state)

    # PWA static & root endpoints
    @app.get("/")
    def pwa_index() -> FileResponse:
        return FileResponse(web_path / "index.html", media_type="text/html; charset=utf-8")

    @app.get("/manifest.webmanifest")
    def pwa_manifest() -> FileResponse:
        return FileResponse(
            web_path / "manifest.webmanifest",
            media_type="application/manifest+json; charset=utf-8",
        )

    @app.get("/sw.js")
    def pwa_sw() -> FileResponse:
        return FileResponse(
            web_path / "sw.js",
            media_type="application/javascript; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    if web_path.exists():
        app.mount("/static", StaticFiles(directory=web_path), name="static")
        app.mount("/", StaticFiles(directory=web_path, html=True), name="web_root")

    return app


app = create_app()
