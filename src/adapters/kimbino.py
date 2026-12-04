"""Kimbino.sk adapter: parses structured product comparison cards across all 4 chains."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from src.adapters.base import CachedHttpClient, canonical_store_id, make_soup
from src.models import Offer
from src.normalizer import (
    classify_category,
    compute_effective_and_unit_price,
    detect_loyalty_program,
    parse_pack_size,
    parse_price_eur,
    parse_printed_unit_price,
    parse_sk_date_range,
    strip_diacritics,
)

BASE_URL = "https://www.kimbino.sk/produkty/{slug}/"


def _clean_kimbino_title(raw_parts: list[str]) -> str:
    """Build clean product title without 'Strana N', date range, or store/price noise."""
    cleaned_parts: list[str] = []
    for part in raw_parts:
        p = part.strip()
        if not p:
            continue
        if re.fullmatch(r"Strana|\d{1,3}", p, re.I):
            continue
        if re.fullmatch(r"\d{1,2}\.\d{1,2}\.\d{4}\s*[-–]?\s*|\s*[-–]\s*", p):
            continue
        if "€" in p:
            continue
        cleaned_parts.append(p)
    joined = ", ".join(cleaned_parts)
    # Remove trailing duplicate phrasing if exact prefix repeats after comma
    tokens = [t.strip() for t in joined.split(",") if t.strip()]
    deduped: list[str] = []
    for tok in tokens:
        if not deduped or tok.lower() != deduped[-1].lower():
            deduped.append(tok)
    return ", ".join(deduped)


class KimbinoAdapter:
    name = "kimbino"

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

        for slug in query_slugs:
            url = BASE_URL.format(slug=slug)
            try:
                html = client.get_text(url)
            except Exception as exc:
                warnings.append(f"Kimbino slug '{slug}' error: {exc}")
                continue
            if not html:
                continue

            soup = make_soup(html)
            for lh in soup.select("div.lower-half"):
                card = lh.parent
                if not card:
                    continue

                price_el = lh.select_one(".price")
                price_text = price_el.get_text(" ", strip=True) if price_el else lh.get_text(" ", strip=True)
                if "€" not in price_text:
                    continue
                price_val = parse_price_eur(price_text)
                if price_val is None:
                    continue

                # Store name inside lower-half excluding price element
                lh_texts = [
                    t.strip()
                    for t in lh.stripped_strings
                    if "€" not in t and t.strip() != price_text
                ]
                store_id = None
                for cand in lh_texts:
                    store_id = canonical_store_id(cand)
                    if store_id:
                        break
                if not store_id or store_id not in enabled_stores:
                    continue

                # Upper portion of card: strings in card excluding lower-half
                lh.extract()
                # Kimbino shows a thumbnail of the leaflet page, not a product shot. Keep it
                # as a last-resort picture; enrich_missing_images prefers a real product photo.
                leaflet_img = card.select_one("figure img[src]")
                leaflet_url = (leaflet_img.get("src") or "").strip() if leaflet_img else ""
                if not leaflet_url.startswith("https://"):
                    leaflet_url = ""
                upper_texts = list(card.stripped_strings)
                full_upper = " ".join(upper_texts)
                valid_from, valid_to = parse_sk_date_range(full_upper)
                # Remove date substring before building title
                upper_no_dates = [
                    t for t in upper_texts
                    if not re.search(r"\d{1,2}\.\d{1,2}\.\d{4}", t)
                ]
                raw_name = _clean_kimbino_title(upper_no_dates)
                if not raw_name:
                    continue

                loyalty_program = detect_loyalty_program(raw_name, store_id)
                is_loyalty = loyalty_program is not None
                price_loyalty = price_val if is_loyalty else None
                price_promo = None if is_loyalty else price_val

                pack_info = parse_pack_size(raw_name)
                printed_unit_price, printed_unit_base = parse_printed_unit_price(raw_name)

                eff_price, unit_price, unit_base, mismatch = compute_effective_and_unit_price(
                    price_regular=None,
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

                norm_name = strip_diacritics(raw_name)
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
                        price_regular_eur=None,
                        price_promo_eur=price_promo,
                        price_loyalty_eur=price_loyalty,
                        loyalty_program=loyalty_program,
                        effective_price_eur=eff_price,
                        printed_unit_price_eur=printed_unit_price,
                        printed_unit_price_base=printed_unit_base,
                        unit_price_eur=unit_price,
                        unit_price_base=unit_base,
                        unit_price_mismatch=mismatch,
                        valid_from=valid_from,
                        valid_to=valid_to,
                        fetched_at=fetched_at,
                        category=classify_category(norm_name),
                        image_url=leaflet_url or None,
                    )
                )

        return offers, warnings
