"""Zlacnene.sk adapter: parses paginated structured product rows for Kaufland & Tesco."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin

from src.adapters.base import CachedHttpClient, make_soup
from src.models import Offer
from src.normalizer import (
    KG_PACK,
    STORE_DEFAULT_LOYALTY,
    classify_category,
    compute_effective_and_unit_price,
    detect_loyalty_program,
    is_counter_100g_per_kg,
    parse_pack_size,
    parse_price_eur,
    parse_printed_unit_price,
    strip_diacritics,
)

# Probing confirmed Kaufland and Tesco have dedicated filtered catalogs on Zlacnene.sk,
# while Lidl and Billa slugs currently fall back to unfiltered site-wide items.
SUPPORTED_STORES = ("kaufland", "tesco")
BASE_URL = "https://www.zlacnene.sk/akciovy-tovar/{store}/"
PAGE_URL = "https://www.zlacnene.sk/akciovy-tovar/{store}/strana-{page}/"

_DISCOUNT_RE = re.compile(r"^-(\d{1,2})\s*%$")
_BOILERPLATE = {"strážiť akciu", "1 predajca", "viac informácií", "viac možností", "€"}


class ZlacneneAdapter:
    name = "zlacnene"

    def __init__(self, max_pages: int = 5) -> None:
        self.max_pages = max_pages

    def fetch_offers(
        self,
        client: CachedHttpClient,
        enabled_stores: set[str],
        owned_loyalty_cards: set[str],
        query_slugs: list[str],
    ) -> tuple[list[Offer], list[str]]:
        offers: list[Offer] = []
        warnings: list[str] = []
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        for store_id in SUPPORTED_STORES:
            if store_id not in enabled_stores:
                continue

            for page in range(1, self.max_pages + 1):
                url = BASE_URL.format(store=store_id) if page == 1 else PAGE_URL.format(store=store_id, page=page)
                try:
                    html = client.get_text(url)
                except Exception as exc:
                    warnings.append(f"Zlacnene {store_id} p{page} error: {exc}")
                    break
                if not html:
                    break

                soup = make_soup(html)

                # Safeguard against silent fallback to unfiltered catalog
                has_store_paging = any(
                    f"/{store_id}/strana-" in a.get("href", "")
                    for a in soup.find_all("a", href=True)
                )
                if page == 1 and not has_store_paging:
                    warnings.append(f"Zlacnene '{store_id}' has no store-specific pagination; skipped.")
                    break

                rows = soup.select("div.row.py-3")
                if not rows:
                    break

                for row in rows:
                    strings = [s.strip() for s in row.stripped_strings if s.strip()]
                    if not strings:
                        continue

                    # Extract discount percentage if present
                    discount_pct: int | None = None
                    promo_note: str | None = None
                    price_val: float | None = None
                    text_parts: list[str] = []

                    for s in strings:
                        low = s.lower()
                        if low in _BOILERPLATE or re.fullmatch(r"\d+\s+predajc(?:a|ovia|ov)", low):
                            continue
                        m_disc = _DISCOUNT_RE.match(s)
                        if m_disc:
                            discount_pct = int(m_disc.group(1))
                            promo_note = s
                            continue
                        if "€" in s or (price_val is None and re.fullmatch(r"\d+[,.]\d{2}", s)):
                            cand = parse_price_eur(s)
                            if cand is not None:
                                price_val = cand
                                continue
                        text_parts.append(s)

                    if price_val is None or not text_parts:
                        continue

                    raw_name = ", ".join(text_parts)
                    price_regular: float | None = None
                    if discount_pct and 0 < discount_pct < 95:
                        price_regular = round(price_val / (1 - discount_pct / 100.0), 2)

                    image_url: str | None = None
                    has_card_icon = False
                    for img in row.find_all("img"):
                        src = (img.get("src") or img.get("data-src") or "").strip()
                        low_src = src.lower()
                        if ("/foto/vyrobky/" in low_src or "/foto/produkty/" in low_src) and not image_url:
                            image_url = urljoin("https://www.zlacnene.sk", src)
                        if "card" in low_src and "retezce" in low_src:
                            has_card_icon = True

                    loyalty_program = detect_loyalty_program(raw_name, store_id)
                    if not loyalty_program and has_card_icon:
                        loyalty_program = STORE_DEFAULT_LOYALTY.get(store_id, "Loyalty Card")
                    is_loyalty = loyalty_program is not None
                    price_loyalty = price_val if is_loyalty else None
                    price_promo = None if is_loyalty else price_val

                    norm_name = strip_diacritics(raw_name)
                    category = classify_category(norm_name)
                    pack_info = parse_pack_size(raw_name)
                    # Kaufland counter items ("100 g/ cca 3kg", "Zubáč filety, 100 g") list the
                    # price per kg; the 100 g is only the selling increment. Confirmed against
                    # KompasZliav, which shows the same items per 100 g.
                    if store_id == "kaufland" and is_counter_100g_per_kg(raw_name, pack_info, category):
                        pack_info = KG_PACK
                    printed_unit_price, printed_unit_base = parse_printed_unit_price(raw_name)

                    eff_price, unit_price, unit_base, mismatch = compute_effective_and_unit_price(
                        price_regular=price_regular,
                        price_promo=price_promo,
                        price_loyalty=price_loyalty,
                        loyalty_program=loyalty_program,
                        pack_info=pack_info,
                        printed_unit_price=printed_unit_price,
                        printed_unit_base=printed_unit_base,
                        owned_loyalty_cards=owned_loyalty_cards,
                    )
                    if eff_price is None:
                        continue

                    offers.append(
                        Offer(
                            store=store_id,
                            source_name=self.name,
                            source_url=url,
                            raw_name=raw_name,
                            normalized_name=norm_name,
                            pack_value=pack_info.pack_value if pack_info else None,
                            pack_unit=pack_info.pack_unit if pack_info else None,
                            pack_count=pack_info.pack_count if pack_info else 1,
                            price_regular_eur=price_regular,
                            price_promo_eur=price_promo,
                            price_loyalty_eur=price_loyalty,
                            loyalty_program=loyalty_program,
                            effective_price_eur=eff_price,
                            printed_unit_price_eur=printed_unit_price,
                            printed_unit_price_base=printed_unit_base,
                            unit_price_eur=unit_price,
                            unit_price_base=unit_base,
                            unit_price_mismatch=mismatch,
                            valid_from=None,
                            valid_to=None,
                            fetched_at=fetched_at,
                            category=category,
                            promo_note=promo_note,
                            image_url=image_url,
                        )
                    )

                if not has_store_paging:
                    break

        return offers, warnings
