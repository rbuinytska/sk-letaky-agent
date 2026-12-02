"""KompasZliav.sk adapter: parses .product-card items from product and store pages."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin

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

PRODUCT_URL = "https://kompaszliav.sk/produkty/{slug}"
STORE_URL = "https://kompaszliav.sk/{store}-letaky"


class KompasZliavAdapter:
    name = "kompaszliav"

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

        urls = [STORE_URL.format(store=s) for s in sorted(enabled_stores)]
        urls.extend(PRODUCT_URL.format(slug=slug) for slug in query_slugs)

        for url in urls:
            try:
                html = client.get_text(url)
            except Exception as exc:
                warnings.append(f"KompasZliav '{url}' error: {exc}")
                continue
            if not html:
                continue

            soup = make_soup(html)
            for card in soup.select(".product-card"):
                price_el = card.select_one(".product-price")
                if not price_el:
                    continue
                price_val = parse_price_eur(price_el.get_text(" ", strip=True))
                if price_val is None:
                    continue

                strings = [s.strip() for s in card.stripped_strings if s.strip()]
                if not strings:
                    continue

                # Store name is typically the first string in .product-card
                store_id = canonical_store_id(strings[0])
                if not store_id or store_id not in enabled_stores:
                    continue

                full_text = " ".join(strings)
                valid_from, valid_to = parse_sk_date_range(full_text)

                # Filter out store name, date range, price, and button labels
                name_parts = [
                    s for s in strings[1:]
                    if "€" not in s
                    and not re.search(r"\d{1,2}\.\d{1,2}\.", s)
                    and not s.lower().startswith("zobraziť")
                ]
                raw_name = " ".join(name_parts).strip()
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

                image_url: str | None = None
                img_candidates = [
                    (img.get("src") or img.get("data-src") or "").strip()
                    for img in card.find_all("img")
                ]
                img_candidates = [s for s in img_candidates if s and "logo" not in s.lower()]
                preferred_imgs = [s for s in img_candidates if "--" in s or "/public/gimg/" in s]
                chosen_img = preferred_imgs[-1] if preferred_imgs else (img_candidates[-1] if img_candidates else None)
                if chosen_img:
                    image_url = urljoin("https://kompaszliav.sk", chosen_img)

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
                        image_url=image_url,
                    )
                )

        return offers, warnings
