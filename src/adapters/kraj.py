"""Official Kraj potravín PDF flyer adapter using PyMuPDF vector spatial layout."""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone

import pymupdf

from src.adapters.base import CachedHttpClient
from src.models import Offer
from src.normalizer import (
    classify_category,
    compute_effective_and_unit_price,
    parse_pack_size,
    parse_price_eur,
    parse_printed_unit_price,
    parse_sk_date_range,
    strip_diacritics,
)

KRAJ_OFFERS_URL = "https://www.krajpotravin.sk/aktualna-ponuka"

_PUBLITAS_RE = re.compile(r"https?://view\.publitas\.com/[^\s\"'<>]+", re.I)
_PDF_URL_RE = re.compile(
    r"https?://view\.publitas\.com/\d+/\d+/pdfs/[^\s\"'<>]+\.pdf(?:\?[^\s\"'<>]+)?",
    re.I,
)
_PRICE_ONLY_RE = re.compile(r"^\d{1,3},\d{2}\s*€?$")
_DISCOUNT_ONLY_RE = re.compile(r"^-\s*\d{1,2}\s*%$")
_UNIT_LINE_RE = re.compile(r"(?:1\s*)?(?:kg|l|ks)\s*=\s*\d+[,.]\d{2,3}", re.I)
_PACK_HINT_RE = re.compile(
    r"\b(?:\d+\s*[x×]\s*)?\d+(?:[,.]\d+)?\s*(?:kg|g|l|ml|ks)\b",
    re.I,
)
_DRAINED_RE = re.compile(r"pevn[ýy]\s+podiel\s+(\d+(?:[,.]\d+)?\s*(?:g|kg|ml|l))", re.I)

_NOISE_SUBSTRINGS = (
    "sledujte nas",
    "krajpotravin",
    "facebook.com",
    "instagram.com",
    "youtube",
    "ponuka plati",
    "najnizsia cena za poslednych",
    "cena s kartou kraj",
    "podiel masa",
    "pultovy predaj",
    "moderne slovenske",
    "z nasho kraja",
    "najoblubenejsie",
    "najcerstvejsie",
    "najchrumkavejsie",
    "najlokalnejsie",
    "cenovy",
    "hit tyzdna",
    "vianocna nalada",
    "mikulasska nadielka",
    "za najkrajsie ceny",
    "krajsia",
)


@dataclass(frozen=True)
class _LineNode:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    max_size: float

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0


@dataclass(frozen=True)
class _PriceNode:
    x0: float
    y0: float
    x1: float
    y1: float
    value: float
    size: float
    is_loyalty_card: bool = False

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0


def _is_noise_line(text: str) -> bool:
    t = text.strip()
    if not t or len(t) <= 1:
        return True
    if re.fullmatch(r"\d{1,3}(?:\s*/\s*\d{4})?", t):
        return True
    if _DISCOUNT_ONLY_RE.fullmatch(t):
        return True
    if re.fullmatch(r"\d{1,3}\s*%", t):
        return True
    norm = strip_diacritics(t).lower()
    if norm in {"karta", "potraviny", "kraj", "akcia"}:
        return True
    return any(sub in norm for sub in _NOISE_SUBSTRINGS)


def _rect_distance(ax0: float, ay0: float, ax1: float, ay1: float, bx0: float, by0: float, bx1: float, by1: float) -> float:
    dx = max(0.0, ax0 - bx1, bx0 - ax1)
    dy = max(0.0, ay0 - by1, by0 - ay1)
    return math.hypot(dx, dy)


def _format_title(parts: list[str], pack_str: str | None) -> str:
    cleaned: list[str] = []
    for part in parts:
        p = re.sub(r"\s+", " ", part).strip(" ,;-|")
        if not p:
            continue
        if p.isupper() and len(p) > 3:
            p = p.capitalize() if not cleaned else p.lower()
        if not cleaned or p.lower() != cleaned[-1].lower():
            cleaned.append(p)
    title = " ".join(cleaned).strip()
    if pack_str:
        norm_title = strip_diacritics(title).lower()
        norm_pack = strip_diacritics(pack_str).lower()
        if norm_pack and norm_pack not in norm_title:
            title = f"{title}, {pack_str}" if title else pack_str
    return title


def _extract_lines(page: pymupdf.Page) -> tuple[list[_PriceNode], list[_PriceNode], list[_LineNode], list[_LineNode]]:
    big_prices: list[_PriceNode] = []
    small_prices: list[_PriceNode] = []
    card_labels: list[_LineNode] = []
    captions: list[_LineNode] = []

    raw_dict = page.get_text("dict")
    for blk in raw_dict.get("blocks", []):
        if blk.get("type") != 0:
            continue
        for ln in blk.get("lines", []):
            dir_vec = ln.get("dir", (1.0, 0.0))
            if dir_vec[0] < 0.85:  # Skip vertical/rotated legal or curved callouts
                continue
            spans = ln.get("spans", [])
            if not spans:
                continue
            text = re.sub(r"\s+", " ", "".join(s.get("text", "") for s in spans)).strip()
            if not text:
                continue
            max_sz = max(float(s.get("size", 0.0)) for s in spans)
            x0, y0, x1, y1 = (float(v) for v in ln["bbox"])

            if "cena s kartou kraj" in strip_diacritics(text).lower():
                card_labels.append(_LineNode(x0, y0, x1, y1, text, max_sz))
                continue

            if _PRICE_ONLY_RE.fullmatch(text):
                val = parse_price_eur(text)
                if val is not None:
                    if max_sz >= 16.0:
                        big_prices.append(_PriceNode(x0, y0, x1, y1, val, max_sz))
                    elif max_sz >= 7.0:
                        small_prices.append(_PriceNode(x0, y0, x1, y1, val, max_sz))
                continue

            if max_sz < 5.5 or max_sz > 15.5:
                continue
            if _is_noise_line(text):
                continue
            captions.append(_LineNode(x0, y0, x1, y1, text, max_sz))

    annotated_big: list[_PriceNode] = []
    for bp in big_prices:
        near_card = any(
            abs(bp.cx - lbl.cx) <= 55.0 and abs(bp.cy - lbl.cy) <= 45.0
            for lbl in card_labels
        )
        annotated_big.append(
            _PriceNode(bp.x0, bp.y0, bp.x1, bp.y1, bp.value, bp.size, is_loyalty_card=near_card)
        )

    return annotated_big, small_prices, card_labels, captions


def _cluster_captions(lines: list[_LineNode]) -> list[list[_LineNode]]:
    sorted_lines = sorted(lines, key=lambda n: (round(n.y0, 1), round(n.x0, 1)))
    clusters: list[list[_LineNode]] = []

    for ln in sorted_lines:
        best_idx: int | None = None
        best_gap = 999.0
        for idx, cl in enumerate(clusters):
            cx0 = min(n.x0 for n in cl)
            cx1 = max(n.x1 for n in cl)
            cy1 = max(n.y1 for n in cl)
            c_cx = (cx0 + cx1) / 2.0

            gap_y = ln.y0 - cy1
            if gap_y < -6.0 or gap_y > 10.5:
                continue

            horiz_overlap = min(cx1, ln.x1) - max(cx0, ln.x0)
            if horiz_overlap < -8.0 and abs(c_cx - ln.cx) > 26.0:
                continue

            new_width = max(cx1, ln.x1) - min(cx0, ln.x0)
            if new_width > 195.0:
                continue

            last_txt = cl[-1].text
            if _UNIT_LINE_RE.search(last_txt) and not (
                _UNIT_LINE_RE.search(ln.text) or _PRICE_ONLY_RE.fullmatch(ln.text)
            ):
                continue

            if gap_y < best_gap:
                best_gap = gap_y
                best_idx = idx

        if best_idx is not None:
            clusters[best_idx].append(ln)
        else:
            clusters.append([ln])

    return clusters


def _find_regular_price_near(
    bp: _PriceNode,
    small_prices: list[_PriceNode],
    trailing_price: float | None,
    promo_price: float,
) -> float | None:
    best_reg: float | None = None
    best_dist = 999.0
    for sp in small_prices:
        if sp.value <= promo_price:
            continue
        dx = max(0.0, sp.x0 - bp.x1, bp.x0 - sp.x1)
        dy = max(0.0, bp.y0 - sp.y1, sp.y0 - bp.y1)
        if dx <= 25.0 and dy <= 22.0 and sp.cy <= bp.cy + 10.0:
            dist = dx + dy
            if dist < best_dist:
                best_dist = dist
                best_reg = sp.value
    if best_reg is not None:
        return best_reg
    if trailing_price is not None and trailing_price > promo_price:
        return trailing_price
    return None


def _parse_page_offers(
    page: pymupdf.Page,
    *,
    source_url: str,
    valid_from: str | None,
    valid_to: str | None,
    fetched_at: str,
    owned_loyalty_cards: set[str],
) -> list[Offer]:
    big_prices, small_prices, _, captions = _extract_lines(page)
    clusters = _cluster_captions(captions)
    offers: list[Offer] = []

    for cl in clusters:
        unit_p: float | None = None
        unit_b: str | None = None
        loy_unit_p: float | None = None
        loy_unit_b: str | None = None
        inline_price: float | None = None
        non_unit_lines: list[str] = []

        for ln in cl:
            txt = ln.text.strip()
            if _UNIT_LINE_RE.search(txt):
                up, ub = parse_printed_unit_price(txt)
                if "kartou kraj" in strip_diacritics(txt).lower():
                    loy_unit_p, loy_unit_b = up, ub
                else:
                    unit_p, unit_b = up, ub
                continue

            if re.fullmatch(r"\d{1,3},\d{2}\s*€?", txt):
                inline_price = parse_price_eur(txt)
                continue

            non_unit_lines.append(txt)

        if not non_unit_lines:
            continue

        joined_non_unit = " ".join(non_unit_lines)
        has_pack = bool(_PACK_HINT_RE.search(joined_non_unit))
        if unit_p is None and loy_unit_p is None and not has_pack:
            continue

        # Identify title vs pack/detail lines
        pack_idx: int | None = None
        for i, line_txt in enumerate(non_unit_lines):
            if _PACK_HINT_RE.search(line_txt):
                pack_idx = i
                break

        if pack_idx is not None:
            title_lines = non_unit_lines[:pack_idx]
            detail_lines = non_unit_lines[pack_idx:]
            if not title_lines:
                # Single-line pack + title (rare) -> strip unit tail for cleaner title
                title_lines = non_unit_lines
                detail_lines = non_unit_lines
        else:
            title_lines = non_unit_lines
            detail_lines = []

        detail_text = " ".join(detail_lines) if detail_lines else joined_non_unit
        pack_info = parse_pack_size(detail_text) or parse_pack_size(joined_non_unit)
        calc_pack = pack_info
        drained_m = _DRAINED_RE.search(joined_non_unit)
        if drained_m:
            drained_pack = parse_pack_size(drained_m.group(1))
            if drained_pack:
                calc_pack = drained_pack

        pack_str = None
        if pack_info:
            val_txt = (
                str(int(pack_info.pack_value))
                if float(pack_info.pack_value).is_integer()
                else str(pack_info.pack_value).replace(".", ",")
            )
            if pack_info.pack_count > 1:
                pack_str = f"{pack_info.pack_count}x{val_txt} {pack_info.pack_unit}"
            else:
                pack_str = f"{val_txt} {pack_info.pack_unit}"

        raw_name = _format_title(title_lines, pack_str)
        if len(raw_name) < 3:
            continue

        cx0 = min(n.x0 for n in cl)
        cy0 = min(n.y0 for n in cl)
        cx1 = max(n.x1 for n in cl)
        cy1 = max(n.y1 for n in cl)
        c_cx = (cx0 + cx1) / 2.0

        # Nearby candidate promo prices
        nearby_big: list[tuple[float, _PriceNode]] = []
        for bp in big_prices:
            dist = _rect_distance(cx0, cy0, cx1, cy1, bp.x0, bp.y0, bp.x1, bp.y1)
            if dist <= 170.0:
                score = dist + abs(bp.cx - c_cx) * 0.25
                nearby_big.append((score, bp))
        nearby_big.sort(key=lambda item: item[0])

        matched_bp: _PriceNode | None = None
        price_promo: float | None = None
        price_loyalty: float | None = None
        loyalty_program: str | None = None

        if unit_p is not None and calc_pack is not None:
            expected_promo = round(calc_pack.base_quantity * unit_p, 2)
            for _, bp in nearby_big:
                if not bp.is_loyalty_card and abs(bp.value - expected_promo) <= 0.03:
                    matched_bp = bp
                    price_promo = bp.value
                    break
            if price_promo is None and expected_promo > 0:
                price_promo = expected_promo
        elif nearby_big:
            non_card = [pair for pair in nearby_big if not pair[1].is_loyalty_card]
            if non_card:
                matched_bp = non_card[0][1]
                price_promo = matched_bp.value

        if loy_unit_p is not None and calc_pack is not None:
            expected_loy = round(calc_pack.base_quantity * loy_unit_p, 2)
            for _, bp in nearby_big:
                if abs(bp.value - expected_loy) <= 0.03:
                    price_loyalty = bp.value
                    break
            if price_loyalty is None and expected_loy > 0:
                price_loyalty = expected_loy
            loyalty_program = "Karta KRAJ"

        if price_promo is None and price_loyalty is None:
            continue

        base_compare_price = price_promo if price_promo is not None else price_loyalty
        price_regular: float | None = None
        if matched_bp is not None and base_compare_price is not None:
            price_regular = _find_regular_price_near(
                matched_bp, small_prices, inline_price, base_compare_price
            )
        elif inline_price is not None and base_compare_price is not None and inline_price > base_compare_price:
            price_regular = inline_price

        printed_up = loy_unit_p if loy_unit_p is not None else unit_p
        printed_ub = loy_unit_b if loy_unit_b is not None else unit_b

        effective, unit_price, unit_base, mismatch = compute_effective_and_unit_price(
            price_regular=price_regular,
            price_promo=price_promo,
            price_loyalty=price_loyalty,
            loyalty_program=loyalty_program,
            pack_info=calc_pack,
            printed_unit_price=printed_up,
            printed_unit_base=printed_ub,
            owned_loyalty_cards=owned_loyalty_cards,
        )
        if effective is None:
            continue

        norm_name = re.sub(r"\s+", " ", strip_diacritics(raw_name).lower()).strip()
        promo_note = None
        if price_regular and price_regular > effective:
            pct = round((price_regular - effective) / price_regular * 100)
            if pct > 0:
                promo_note = f"-{pct}%"

        offers.append(
            Offer(
                store="kraj",
                source_name="kraj_pdf",
                source_url=source_url,
                raw_name=raw_name,
                normalized_name=norm_name,
                pack_value=pack_info.pack_value if pack_info else None,
                pack_unit=pack_info.pack_unit if pack_info else None,
                pack_count=pack_info.pack_count if pack_info else 1,
                price_regular_eur=price_regular,
                price_promo_eur=price_promo,
                price_loyalty_eur=price_loyalty,
                loyalty_program=loyalty_program,
                effective_price_eur=effective,
                printed_unit_price_eur=printed_up,
                printed_unit_price_base=printed_ub,
                unit_price_eur=unit_price,
                unit_price_base=unit_base,
                unit_price_mismatch=mismatch,
                valid_from=valid_from,
                valid_to=valid_to,
                fetched_at=fetched_at,
                category=classify_category(norm_name),
                promo_note=promo_note,
                image_url=None,
            )
        )

    return offers


class KrajAdapter:
    """Fetches and parses official Kraj potravín Publitas weekly PDF flyers."""

    name = "kraj_pdf"

    def fetch_offers(
        self,
        client: CachedHttpClient,
        enabled_stores: set[str],
        owned_loyalty_cards: set[str],
        query_slugs: list[str],
    ) -> tuple[list[Offer], list[str]]:
        if "kraj" not in enabled_stores:
            return [], []

        warnings: list[str] = []
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

        landing_html = client.get_text(KRAJ_OFFERS_URL)
        if not landing_html:
            return [], ["Kraj: nepodarilo sa načítať krajpotravin.sk/aktualna-ponuka"]

        pub_match = _PUBLITAS_RE.search(landing_html)
        if not pub_match:
            return [], ["Kraj: nenašiel sa Publitas iframe na krajpotravin.sk"]
        publitas_url = html.unescape(pub_match.group(0))

        viewer_html = client.get_text(publitas_url)
        if not viewer_html:
            return [], [f"Kraj: nepodarilo sa načítať Publitas ({publitas_url})"]

        pdf_match = _PDF_URL_RE.search(viewer_html)
        if not pdf_match:
            return [], ["Kraj: nenašiel sa odkaz na PDF leták v Publitas viewery"]
        pdf_url = html.unescape(pdf_match.group(0))

        pdf_bytes = client.get_bytes(pdf_url, ext=".pdf")
        if not pdf_bytes:
            return [], ["Kraj: nepodarilo sa stiahnuť PDF leták"]

        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        valid_from, valid_to = None, None
        for pno in range(min(2, len(doc))):
            vf, vt = parse_sk_date_range(doc[pno].get_text("text"))
            if vf or vt:
                valid_from, valid_to = vf, vt
                break

        offers: list[Offer] = []
        for page in doc:
            offers.extend(
                _parse_page_offers(
                    page,
                    source_url=KRAJ_OFFERS_URL,
                    valid_from=valid_from,
                    valid_to=valid_to,
                    fetched_at=fetched_at,
                    owned_loyalty_cards=owned_loyalty_cards,
                )
            )

        if not offers:
            warnings.append("Kraj PDF načítané, ale nepodarilo sa extrahovať položky.")

        return offers, warnings
