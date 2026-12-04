"""API tests for FastAPI backend and PWA routes using isolated temp storage."""

from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from src.api import create_app
from src.db import OfferDatabase
from src.models import Offer, RunSummary, StoreRunStatus
from src.normalizer import strip_diacritics


def _seed_app(tmp_path: Path) -> TestClient:
    db_path = tmp_path / "test.db"
    stores_path = tmp_path / "stores.yaml"
    watchlist_path = tmp_path / "watchlist.yaml"

    stores_path.write_text(
        "enabled_stores: [lidl, kaufland, tesco, billa]\n"
        "owned_loyalty_cards: [Lidl Plus, Clubcard]\n",
        encoding="utf-8",
    )
    watchlist_path.write_text(
        "items:\n"
        "  - id: maslo\n"
        "    name_ru: Сливочное масло\n"
        "    query_slugs: [maslo]\n"
        "    include_keywords: [maslo]\n"
        "    exclude_keywords: [arasidove]\n"
        "    preferred_unit: kg\n"
        "  - id: mlieko\n"
        "    name_ru: Молоко\n"
        "    query_slugs: [mlieko]\n"
        "    include_keywords: [mlieko]\n"
        "    exclude_keywords: [telove]\n"
        "    preferred_unit: l\n",
        encoding="utf-8",
    )

    offers = [
        Offer(
            store="lidl",
            source_name="kimbino",
            source_url="https://example.com/1",
            raw_name="Pilos Maslo 250 g (Lidl Plus)",
            normalized_name=strip_diacritics("Pilos Maslo 250 g (Lidl Plus)"),
            pack_value=250.0,
            pack_unit="g",
            price_regular_eur=2.99,
            price_promo_eur=2.19,
            price_loyalty_eur=1.79,
            loyalty_program="Lidl Plus",
            effective_price_eur=1.79,
            unit_price_eur=7.16,
            unit_price_base="kg",
            valid_from="2026-11-30",
            valid_to="2026-12-06",
            fetched_at="2026-12-02T15:00:00",
            category="dairy",
            image_url="https://example.com/img/lidl-maslo.jpg",
        ),
        Offer(
            store="tesco",
            source_name="kimbino",
            source_url="https://example.com/2",
            raw_name="Maslo 200 g",
            normalized_name=strip_diacritics("Maslo 200 g"),
            pack_value=200.0,
            pack_unit="g",
            price_regular_eur=1.99,
            price_promo_eur=0.99,
            effective_price_eur=0.99,
            unit_price_eur=4.95,
            unit_price_base="kg",
            valid_from="2026-12-02",
            valid_to="2026-12-06",
            fetched_at="2026-12-02T15:00:00",
            category="dairy",
            image_url="https://example.com/img/tesco-maslo.jpg",
        ),
        Offer(
            store="kaufland",
            source_name="kompaszliav",
            source_url="https://example.com/3",
            raw_name="Trvanlivé mlieko 1,5 % 1 l",
            normalized_name=strip_diacritics("Trvanlivé mlieko 1,5 % 1 l"),
            pack_value=1.0,
            pack_unit="l",
            price_promo_eur=0.57,
            effective_price_eur=0.57,
            unit_price_eur=0.57,
            unit_price_base="l",
            fetched_at="2026-12-02T15:00:00",
            category="dairy",
            image_url="https://example.com/img/kaufland-mlieko.jpg",
        ),
    ]
    summary = RunSummary(
        run_id="run_test_1",
        started_at="2026-12-02T15:00:00",
        finished_at="2026-12-02T15:00:05",
        total_offers=len(offers),
        store_statuses=[
            StoreRunStatus(store="lidl", adapter="kimbino:1", status="ok", offers_count=1),
            StoreRunStatus(store="tesco", adapter="kimbino:1", status="ok", offers_count=1),
            StoreRunStatus(store="kaufland", adapter="kompaszliav:1", status="ok", offers_count=1),
        ],
    )
    with OfferDatabase(db_path) as db:
        db.save_run(summary, offers)

    web_dir = Path("web")
    app = create_app(
        db_path=db_path,
        stores_cfg_path=stores_path,
        watchlist_path=watchlist_path,
        web_dir=web_dir,
    )
    return TestClient(app)


def test_pwa_shell_routes(tmp_path: Path) -> None:
    client = _seed_app(tmp_path)
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "SK Letáky" in r_idx.text

    r_man = client.get("/manifest.webmanifest")
    assert r_man.status_code == 200
    assert r_man.json()["short_name"] == "SK Letáky"

    r_sw = client.get("/sw.js")
    assert r_sw.status_code == 200
    assert "CACHE_NAME" in r_sw.text


def test_dashboard_and_settings_and_targets(tmp_path: Path) -> None:
    client = _seed_app(tmp_path)
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["total_offers"] == 3

    dash = client.get("/api/dashboard").json()
    assert dash["basket_plan"]["items_covered"] == 2
    maslo = next(i for i in dash["watchlist"] if i["id"] == "maslo")
    assert maslo["best"]["store"] == "tesco"
    assert maslo["best"]["unit_price_eur"] == 4.95

    # Disable Tesco & set price target for mlieko
    upd = client.put(
        "/api/settings",
        json={"enabled_stores": ["lidl", "kaufland"], "price_targets": {"mlieko": 0.60}},
    )
    assert upd.status_code == 200
    dash2 = client.get("/api/dashboard").json()
    maslo2 = next(i for i in dash2["watchlist"] if i["id"] == "maslo")
    mlieko2 = next(i for i in dash2["watchlist"] if i["id"] == "mlieko")
    assert maslo2["best"]["store"] == "lidl"
    assert mlieko2["target_hit"] is True


def test_offers_search_and_watchlist_crud(tmp_path: Path) -> None:
    client = _seed_app(tmp_path)

    res = client.get("/api/offers", params={"q": "mlieko", "store": "kaufland"}).json()
    assert res["count"] == 1
    assert res["items"][0]["store"] == "kaufland"
    assert res["items"][0]["image_url"] == "https://example.com/img/kaufland-mlieko.jpg"

    # Russian query + category + max_price combined filters
    res_ru = client.get("/api/offers", params={"q": "масло", "category": "dairy", "max_price": 1.50}).json()
    assert res_ru["count"] == 1
    assert res_ru["items"][0]["store"] == "tesco"

    res_disc = client.get("/api/offers", params={"only_discounted": "true", "only_loyalty": "true"}).json()
    assert res_disc["count"] == 1
    assert res_disc["items"][0]["loyalty_program"] == "Lidl Plus"

    created = client.post(
        "/api/watchlist",
        json={
            "name_ru": "Кофе в зёрнах",
            "include_keywords": ["zrnkova kava"],
            "exclude_keywords": ["kapsule"],
            "preferred_unit": "kg",
            "query_slugs": ["kava"],
        },
    )
    assert created.status_code == 201
    item_id = created.json()["id"]

    dash = client.get("/api/dashboard").json()
    assert any(it["id"] == item_id for it in dash["watchlist"])

    deleted = client.delete(f"/api/watchlist/{item_id}")
    assert deleted.status_code == 200
    dash_after = client.get("/api/dashboard").json()
    assert not any(it["id"] == item_id for it in dash_after["watchlist"])


def test_enrich_missing_images() -> None:
    from src.service import enrich_missing_images

    kimbino_offer = Offer(
        store="tesco",
        source_name="kimbino",
        source_url="https://example.com/k",
        raw_name="Maslo, 200 g",
        normalized_name="maslo, 200 g",
        effective_price_eur=0.99,
        fetched_at="2026-12-02T16:00:00",
        image_url=None,
    )
    kompas_offer = Offer(
        store="tesco",
        source_name="kompaszliav",
        source_url="https://example.com/c",
        raw_name="Maslo 200 g",
        normalized_name="maslo 200 g",
        effective_price_eur=0.99,
        fetched_at="2026-12-02T16:00:00",
        image_url="https://kompaszliav.sk/public/gimg/maslo.jpg",
    )
    unrelated = Offer(
        store="lidl",
        source_name="kimbino",
        source_url="https://example.com/u",
        raw_name="Kava 250 g",
        normalized_name="kava 250 g",
        effective_price_eur=2.39,
        fetched_at="2026-12-02T16:00:00",
        image_url=None,
    )

    out = enrich_missing_images([kimbino_offer, kompas_offer, unrelated])
    assert out[0].image_url == "https://kompaszliav.sk/public/gimg/maslo.jpg"
    assert out[2].image_url is None


def test_export_static_bundle_and_root_routes(tmp_path: Path) -> None:
    import json
    from src.service import export_static_bundle

    db_path = tmp_path / "test.db"
    stores_path = tmp_path / "stores.yaml"
    watchlist_path = tmp_path / "watchlist.yaml"
    stores_path.write_text("enabled_stores: [lidl, tesco]\nowned_loyalty_cards: [Lidl Plus]\n", encoding="utf-8")
    watchlist_path.write_text(
        "items:\n  - id: maslo\n    name_ru: Maslo\n    include_keywords: [maslo]\n    preferred_unit: kg\n",
        encoding="utf-8",
    )
    offer = Offer(
        store="tesco",
        source_name="kompaszliav",
        source_url="https://example.com",
        raw_name="Maslo 200 g",
        normalized_name="maslo 200 g",
        effective_price_eur=0.99,
        fetched_at="2026-12-02T16:00:00",
    )
    summary = RunSummary(
        run_id="run_static_1",
        started_at="2026-12-02T16:00:00",
        finished_at="2026-12-02T16:00:02",
        total_offers=1,
        store_statuses=[StoreRunStatus(store="tesco", adapter="kompaszliav:1", status="ok", offers_count=1)],
    )
    with OfferDatabase(db_path) as db:
        db.save_run(summary, [offer])

    bundle_path = tmp_path / "web" / "data" / "latest.json"
    out = export_static_bundle(
        db_path=db_path,
        stores_cfg_path=stores_path,
        watchlist_path=watchlist_path,
        out_path=bundle_path,
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["run"]["run_id"] == "run_static_1"
    assert len(data["watchlist"]) == 1
    assert len(data["offers"]) == 1
    assert data["offers"][0]["category"] == "dairy"

    client = _seed_app(tmp_path)
    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200


def test_kraj_store_and_karta_kraj_filtering(tmp_path: Path) -> None:
    db_path = tmp_path / "letaky_kraj.db"
    stores_path = tmp_path / "stores.yaml"
    watchlist_path = tmp_path / "watchlist.yaml"
    stores_path.write_text(
        "enabled_stores:\n  - kraj\nowned_loyalty_cards:\n  - \"Karta KRAJ\"\n",
        encoding="utf-8",
    )
    watchlist_path.write_text(
        "items:\n  - id: smotana\n    name_ru: Smotana\n    include_keywords: [smotana]\n    preferred_unit: kg\n",
        encoding="utf-8",
    )
    offer = Offer(
        store="kraj",
        source_name="kraj_pdf",
        source_url="https://www.krajpotravin.sk/aktualna-ponuka",
        raw_name="Rajo smotana kyslá, 250 g",
        normalized_name=strip_diacritics("Rajo smotana kyslá, 250 g"),
        pack_value=250.0,
        pack_unit="g",
        price_promo_eur=0.89,
        price_loyalty_eur=0.69,
        loyalty_program="Karta KRAJ",
        effective_price_eur=0.69,
        printed_unit_price_eur=2.76,
        printed_unit_price_base="kg",
        unit_price_eur=2.76,
        unit_price_base="kg",
        fetched_at="2026-12-04T15:00:00",
        category="dairy",
    )
    summary = RunSummary(
        run_id="run_kraj_1",
        started_at="2026-12-04T15:00:00",
        finished_at="2026-12-04T15:00:02",
        total_offers=1,
        store_statuses=[StoreRunStatus(store="kraj", adapter="kraj_pdf:1", status="ok", offers_count=1)],
    )
    with OfferDatabase(db_path) as db:
        db.save_run(summary, [offer])

    client = TestClient(
        create_app(
            db_path=db_path,
            stores_cfg_path=stores_path,
            watchlist_path=watchlist_path,
            web_dir=Path("web"),
        )
    )
    res_with_card = client.get("/api/offers", params={"store": "kraj"}).json()
    assert res_with_card["count"] == 1
    assert res_with_card["items"][0]["effective_price_eur"] == 0.69

    client.put("/api/settings", json={"owned_loyalty_cards": []})
    res_no_card = client.get("/api/offers", params={"store": "kraj"}).json()
    assert res_no_card["items"][0]["effective_price_eur"] == 0.89



def test_enrich_images_prefers_product_photo_and_needs_same_product() -> None:
    from src.service import dedupe_offers, enrich_missing_images

    def offer(name: str, price: float, img: str | None, store: str = "lidl", source: str = "kimbino") -> Offer:
        return Offer(
            store=store,
            source_name=source,
            source_url="https://example.com",
            raw_name=name,
            normalized_name=name.lower(),
            effective_price_eur=price,
            fetched_at="2026-12-04T10:00:00",
            image_url=img,
        )

    leaflet = "https://eu.kimbicdn.com/thumbor/x/sk/data/1/135368/15.jpg"
    eggs_kimbino = offer("cerstve vajcia m, 30 kusov", 4.99, leaflet)
    eggs_photo = offer("cerstve vajcia m", 4.99, "https://kompaszliav.sk/eggs.jpg", source="kompaszliav")
    ariel = offer("ariel gel na pranie viac druhov", 9.99, None)
    persil = offer("persil gel na pranie viac druhov", 9.99, "https://kompaszliav.sk/persil.jpg", source="kompaszliav")
    lonely = offer("vajcia lidl 10 ks", 2.49, leaflet, store="billa")

    out = enrich_missing_images([eggs_kimbino, eggs_photo, ariel, persil, lonely])
    # A real product photo replaces the leaflet-page thumbnail
    assert out[0].image_url == "https://kompaszliav.sk/eggs.jpg"
    # Same price and shared generic words are not enough: Ariel must not get Persil's photo
    assert out[2].image_url is None
    # Nothing better to borrow: the leaflet thumbnail stays
    assert out[4].image_url == leaflet

    # Dedupe prefers the product photo over a leaflet thumbnail for the same offer
    a = offer("maslo 250 g", 2.29, leaflet)
    b = offer("maslo 250 g", 2.29, "https://kompaszliav.sk/maslo.jpg", source="kompaszliav")
    assert dedupe_offers([a, b])[0].image_url == "https://kompaszliav.sk/maslo.jpg"
