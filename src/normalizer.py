"""Slovak text, price, pack-size, loyalty, and unit-price normalization."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Map common Slovak loyalty keywords to canonical program names
LOYALTY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\blidl\s*plus\b|\blp\s*:", re.I), "Lidl Plus"),
    (re.compile(r"\bkaufland\s*card\b|\bk[\s-]?card\b", re.I), "Kaufland Card"),
    (re.compile(r"\bclub\s*card\b", re.I), "Clubcard"),
    (re.compile(r"\bbilla\s*(?:bonus(?:\s*card)?|card)\b", re.I), "Billa Bonus"),
    (re.compile(r"\bkarta\s*kraj\b|\bs\s+kartou\s+kraj\b", re.I), "Karta KRAJ"),
    (re.compile(r"\bs\s+(?:kartou|aplikaciou|appkou)\b", re.I), "Loyalty Card"),
]

STORE_DEFAULT_LOYALTY: dict[str, str] = {
    "lidl": "Lidl Plus",
    "kaufland": "Kaufland Card",
    "tesco": "Clubcard",
    "billa": "Billa Bonus",
    "kraj": "Karta KRAJ",
}


def strip_diacritics(text: str) -> str:
    """Normalize text to lowercase ASCII without Slovak diacritics."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    collapsed = re.sub(r"\s+", " ", ascii_text).strip().lower()
    # Fix split decimal commas like "0, 32" or "1, 5 %" -> "0,32", "1,5 %"
    return re.sub(r"(\d),\s+(\d)", r"\1,\2", collapsed)


def parse_price_eur(text: str | float | int | None, precision: int | None = 2) -> float | None:
    """Parse Slovak/EU euro price strings like '2,99 €', '13,980 €', or '0.89'."""
    if text is None:
        return None
    if isinstance(text, (int, float)):
        val = float(text)
        if val <= 0:
            return None
        return round(val, precision) if precision is not None else val

    cleaned = str(text).replace("\xa0", " ").strip()
    # Match number with comma or dot decimal (e.g. 12,99, 2.99, or 13,980)
    m = re.search(r"(\d{1,4}(?:[ \u00a0]\d{3})*[,.]\d{1,3}|\d{1,4})\s*€?", cleaned)
    if not m:
        return None
    num_str = m.group(1).replace(" ", "").replace("\u00a0", "").replace(",", ".")
    try:
        val = float(num_str)
    except ValueError:
        return None
    if val <= 0:
        return None
    return round(val, precision) if precision is not None else val


@dataclass(frozen=True)
class PackInfo:
    pack_value: float
    pack_unit: str
    pack_count: int
    base_quantity: float
    base_unit: str  # 'kg', 'l', or 'ks'


# Matches multipacks like "6 x 0,33 l", "6x1,5l", "2 x 250 g" or single "500 g", "1,5 l", "10 ks"
_UNIT_PATTERN = (
    r"kg|g|dkg|dag|ml|cl|dl|l|ks|kusov|kusy|kus|kotucikov|kotucik|roliek|rolka|rola|role|roli|"
    r"platkov|bal|rol|tbl|tab|pd|prani|davok|davky"
)
# "6 x 0,33 l", "2x250 g", and "3ksx50g" / "3 ks x 50 g"
_MULTIPACK_RE = re.compile(
    rf"(?<!\d)(\d{{1,2}})\s*(?:ks\s*)?[x×]\s*(\d+(?:[,.]\d+)?)\s*({_UNIT_PATTERN})\b",
    re.I,
)
_SINGLEPACK_RE = re.compile(
    rf"(?<!\d)(\d+(?:[,.]\d+)?)\s*({_UNIT_PATTERN})\b",
    re.I,
)
# Also handle e.g. "0,5-1 kg" or "cca 500 g" by picking the number before the unit
_UNIT_CONVERT: dict[str, tuple[str, float]] = {
    "kg": ("kg", 1.0),
    "g": ("kg", 0.001),
    "dkg": ("kg", 0.01),
    "dag": ("kg", 0.01),
    "l": ("l", 1.0),
    "dl": ("l", 0.1),
    "cl": ("l", 0.01),
    "ml": ("l", 0.001),
    "ks": ("ks", 1.0),
    "kusov": ("ks", 1.0),
    "kusy": ("ks", 1.0),
    "kus": ("ks", 1.0),
    "kotucikov": ("ks", 1.0),
    "kotucik": ("ks", 1.0),
    "roliek": ("ks", 1.0),
    "rolka": ("ks", 1.0),
    "rola": ("ks", 1.0),
    "role": ("ks", 1.0),
    "roli": ("ks", 1.0),
    "pd": ("ks", 1.0),
    "prani": ("ks", 1.0),
    "davok": ("ks", 1.0),
    "davky": ("ks", 1.0),
    "platkov": ("ks", 1.0),
    "rol": ("ks", 1.0),
    "tbl": ("ks", 1.0),
    "tab": ("ks", 1.0),
    "bal": ("ks", 1.0),
}


def parse_pack_size(text: str) -> PackInfo | None:
    """Extract pack size and convert to canonical base quantity ('kg', 'l', or 'ks')."""
    if not text:
        return None
    normalized = strip_diacritics(text)

    # Ignore printed unit-price expressions like "1 kg = 5,98 €" or "1 kotucik = 0,32"
    cleaned = re.sub(
        rf"(?:\b1\s*)?(?:{_UNIT_PATTERN})\s*=\s*\d+[,.]\d+",
        " ",
        normalized,
    )

    m_multi = _MULTIPACK_RE.search(cleaned)
    if m_multi:
        count = int(m_multi.group(1))
        val = float(m_multi.group(2).replace(",", "."))
        unit = m_multi.group(3).lower()
        if count > 0 and val > 0 and unit in _UNIT_CONVERT:
            base_unit, factor = _UNIT_CONVERT[unit]
            return PackInfo(
                pack_value=val,
                pack_unit=unit,
                pack_count=count,
                base_quantity=round(count * val * factor, 6),
                base_unit=base_unit,
            )

    # Collect single matches; skip percentage-like fat indicators or bogus zero values
    matches = list(_SINGLEPACK_RE.finditer(cleaned))
    if not matches:
        return None

    # Prefer weight/volume units over generic 'bal' if multiple tokens appear
    preferred = [
        m for m in matches if m.group(2).lower() in {"kg", "g", "dkg", "dag", "l", "ml", "cl", "dl"}
    ]
    chosen = preferred[-1] if preferred else matches[-1]
    val = float(chosen.group(1).replace(",", "."))
    unit = chosen.group(2).lower()
    if val <= 0 or unit not in _UNIT_CONVERT:
        return None
    base_unit, factor = _UNIT_CONVERT[unit]
    return PackInfo(
        pack_value=val,
        pack_unit=unit,
        pack_count=1,
        base_quantity=round(val * factor, 6),
        base_unit=base_unit,
    )


KG_PACK = PackInfo(pack_value=1.0, pack_unit="kg", pack_count=1, base_quantity=1.0, base_unit="kg")

# Deli-counter rows on Zlacnene: "pultový predaj, 100 g/ 1kg", "30 % 100 g/ cca 3kg".
# The listed price is per 1 kg; "100 g/" only names the selling increment.
_DELI_PER_KG_RE = re.compile(r"(?<![\d,.])100\s*g\s*/")


def is_deli_per_kg(text: str) -> bool:
    """True when a name marks a counter item whose listed price is per kg ('100 g/ …')."""
    if not text:
        return False
    return bool(_DELI_PER_KG_RE.search(strip_diacritics(text)))


def is_counter_100g_per_kg(text: str, pack_info: PackInfo | None, category: str) -> bool:
    """Kaufland counter meat, fish and cheese on Zlacnene: 'Zubáč filety, 100 g' at 16,90 € is per kg.

    Only a single 100 g pack of fresh meat/dairy, or anything sold 'pultový predaj', qualifies; a
    100 g jar of coffee or a '4 x 100 g' multipack keeps its pack price.
    """
    if is_deli_per_kg(text):
        return True
    if not pack_info or pack_info.pack_count != 1 or pack_info.pack_unit != "g" or pack_info.pack_value != 100:
        return False
    return category in {"meat", "dairy"} or "pultov" in strip_diacritics(text)


_PRINTED_UNIT_RE = re.compile(
    r"(?:(?:1\s*)?(kg|l|ks|kotucik|kus|rolka|rola)\s*=\s*(\d+[,.]\d{2,3})\s*€?)|(?:(\d+[,.]\d{2,3})\s*€?\s*/\s*(?:1\s*)?(kg|l|ks|kotucik|kus|rolka|rola))",
    re.I,
)


def parse_printed_unit_price(text: str) -> tuple[float | None, str | None]:
    """Parse printed unit price like '1 kg = 5,98 €', '1 kg = 13,980 €', or '5,98 €/kg'."""
    if not text:
        return None, None
    norm = strip_diacritics(text.replace("\xa0", " "))
    matches = list(_PRINTED_UNIT_RE.finditer(norm))
    if not matches:
        return None, None
    # Prefer the last match (e.g., LP loyalty unit price if both regular and LP are printed)
    m = matches[-1]
    raw_base = (m.group(1) or m.group(4) or "").lower()
    base = "ks" if raw_base in {"ks", "kotucik", "kus", "rolka", "rola"} else raw_base
    price = parse_price_eur(m.group(2) or m.group(3), precision=3)
    return price, base


def detect_loyalty_program(text: str, store: str | None = None) -> str | None:
    """Detect whether an offer mentions a Slovak loyalty card program."""
    if not text:
        return None
    norm = strip_diacritics(text)
    for pattern, program in LOYALTY_PATTERNS:
        if pattern.search(norm):
            if program == "Loyalty Card" and store and store.lower() in STORE_DEFAULT_LOYALTY:
                return STORE_DEFAULT_LOYALTY[store.lower()]
            return program
    return None


def compute_effective_and_unit_price(
    *,
    price_regular: float | None,
    price_promo: float | None,
    price_loyalty: float | None,
    loyalty_program: str | None,
    pack_info: PackInfo | None,
    printed_unit_price: float | None,
    printed_unit_base: str | None,
    owned_loyalty_cards: set[str] | None = None,
) -> tuple[float | None, float | None, str | None, bool]:
    """Compute effective price for the user, unit price, and mismatch flag."""
    candidates: list[float] = []
    if price_promo is not None and price_promo > 0:
        candidates.append(price_promo)
    if price_loyalty is not None and price_loyalty > 0:
        if owned_loyalty_cards is None or (loyalty_program and loyalty_program in owned_loyalty_cards):
            candidates.append(price_loyalty)
        elif not candidates and price_regular is None:
            # Even if card list didn't explicitly include generic tag, keep fallback only if no other price
            candidates.append(price_loyalty)
    if not candidates and price_regular is not None and price_regular > 0:
        candidates.append(price_regular)

    if not candidates:
        return None, None, None, False

    effective = round(min(candidates), 2)

    unit_price: float | None = None
    unit_base: str | None = None
    mismatch = False

    if pack_info and pack_info.base_quantity > 0:
        raw_unit = effective / pack_info.base_quantity
        # Keep sub-cent precision for cheap per-piece items (0,99 € / 120 ks = 0,0083 €/ks)
        unit_price = round(raw_unit, 2) if raw_unit >= 0.1 else round(raw_unit, 4)
        unit_base = pack_info.base_unit
        if printed_unit_price and printed_unit_base == unit_base and unit_price > 0:
            rel_diff = abs(unit_price - printed_unit_price) / max(unit_price, printed_unit_price)
            if rel_diff > 0.15:
                mismatch = True
    elif printed_unit_price and printed_unit_base:
        unit_price = round(printed_unit_price, 2)
        unit_base = printed_unit_base

    return effective, unit_price, unit_base, mismatch


_DATE_RANGE_RE = re.compile(
    r"(\d{1,2})\.\s*(\d{1,2})\.\s*(?:(\d{4}))?\s*(?:[-–]|\bdo\b)\s*(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})",
    re.I,
)


def parse_sk_date_range(text: str) -> tuple[str | None, str | None]:
    """Parse Slovak date range like '30.11.2026 - 06.12.2026' or 'od 3. 12. do 9. 12. 2026'."""
    if not text:
        return None, None
    m = _DATE_RANGE_RE.search(text.replace("\xa0", " "))
    if not m:
        return None, None
    d1, m1, y1, d2, m2, y2 = m.groups()
    end_year = int(y2)
    start_year = int(y1) if y1 else (end_year - 1 if int(m1) > int(m2) else end_year)
    return f"{start_year:04d}-{int(m1):02d}-{int(d1):02d}", f"{end_year:04d}-{int(m2):02d}-{int(d2):02d}"


# Keywords are word-start stems: "kurac" matches "kuracie", but "caj" no longer fires inside
# an unrelated word. Checked in order; the first category with a hit wins.

# Unambiguous phrases and brands that must win over the generic rules below
# (e.g. "vaječný likér" is a drink, "telové mlieko" is cosmetics, "Kinder" is sweets).
_CATEGORY_OVERRIDES: list[tuple[str, tuple[str, ...]]] = [
    ("meat", ("losos", "tuniak", "sardin", "makrel", "tresc", "sled", "marlin", "ryb", "edelsalam", "gasparik", "gaspark", "chicharr")),
    ("drinks", ("liker", "vajecny sen", "liehovin", "alk.", "alkohol", "tatratea")),
    ("bakery_grocery", ("cestovin", "cestlovin", "rezance", "croissant", "dresing", "majonez", "majolenk", "hellmann", "omack", "keciup", "kecup")),
    ("sweets", ("kinder", "milka", "horalk", "tatrank", "haribo", "oreo", "orion", "figaro", "cokolad", "chupa", "zuvack", "kit kat", "trubick")),
    ("household", (
        "telove mlieko", "pletov", "kozmet", "vreckovk", "deodor", "dezodor", "antiperspir",
        "persil", "perwoll", "ariel", "lenor", "jar ", "axe ", "dove ", "nivea", "colgate", "gillette",
        "dermacol", "airwick", "osviezov", "bref ", "wc ", "tento ",
    )),
]

_CATEGORY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("meat", ("kurac", "kurc", "sliepk", "bravc", "hovadz", "telac", "morcac", "kacac", "maso", "sunka", "parky", "sekana", "pasteta", "klobas", "salam", "slanina", "chorizo", "losos", "tuniak", "ryb", "pstruh", "kapor", "zubac", "filet", "rezen", "krkovick", "stehn", "kare", "pecen", "rebier", "bocik")),
    ("dairy", ("mlieko", "mliec", "maslo", "syr", "eidam", "gouda", "emental", "emmental", "cheddar", "hrinovec", "jogurt", "skyr", "tvaroh", "smotan", "kefir", "bryndz", "niva", "hermelin", "mozzarell", "parmezan", "palmarin", "hera", "margar", "zakys", "acidko", "pribinacek")),
    ("drinks", ("kava", "espresso", "cappucc", "nescafe", "caj ", "caj,", "voda", "vody", "mineralk", "mattoni", "gemerka", "budis", "rajec", "baldovska", "dzus", "limonad", "cola", "kofola", "sprite", "fanta", "pivo", "leziak", "radler", "birell", "cider", "vino", "prosecco", "sekt", "vermouth", "vodka", "tequila", "becherovka", "whisk", "rum", "gin", "borovick", "slivovic", "marhulovic", "napoj", "energy", "sirup", "jupi", "kubik")),
    ("sweets", ("cokolad", "keks", "susienk", "oblatk", "cukrik", "bonbon", "mikulas", "kalendar", "lentilk", "nutella", "dezert", "zmrzlin", "chips", "lupienk", "orech", "kesu", "pistaci", "mandl", "tycink", "pernik", "puding", "zele ")),
    # After sweets so "čokoládové vajíčka" stay sweets; liqueur and pasta are overrides above.
    ("eggs", ("vajc", "vajec", "vajic", "melanz")),
    ("produce", ("banan", "jablk", "hrusk", "pomaranc", "mandarink", "citron", "grapefruit", "pomelo", "hrozn", "jahod", "kiwi", "kivi", "mango", "paradajk", "rajciak", "uhork", "paprik", "zemiak", "bataty", "cibul", "cesnak", "mrkv", "salat", "kapust", "brokolic", "karfiol", "hokaido", "tekvic", "avokad", "ovocie", "zelenin", "huby", "sampinon", "hrasok", "kukuric", "cucoried", "malin", "brusnic")),
    ("bakery_grocery", ("chlieb", "pecivo", "peciva", "rozok", "rozky", "kaizerk", "donut", "bageta", "muka", "cukor", "ryza", "spagety", "penne", "olej", "ocot", "sol ", "ovsen", "vlock", "fazul", "sosovic", "olivy", "grissini", "konzerv", "horcic", "chren", "med ", "skoric", "kypriaci", "drozdi", "poleva", "prasok")),
    ("household", ("toalet", "papier", "utierk", "servitk", "praci", "pranie", "avivaz", "cistic", "cistiac", "saponat", "mydlo", "sampon", "sprchov", "zubn", "plienk", "vlozky", "tampon", "kapsul")),
]

_CATEGORY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (cat, re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(kw) for kw in keywords) + ")"))
    for cat, keywords in _CATEGORY_OVERRIDES + _CATEGORY_RULES
]


def classify_category(normalized_name: str) -> str:
    """Classify a normalized Slovak offer name into a coarse grocery category."""
    if not normalized_name:
        return "other"
    # Pad so keywords ending in a space ("jar ", "sol ") also match at the end of the name.
    text = strip_diacritics(normalized_name) + " "
    for cat, pattern in _CATEGORY_PATTERNS:
        if pattern.search(text):
            return cat
    return "other"


_RU_TO_SK_MAP: dict[str, list[str]] = {
    "масло": ["maslo", "olej"],
    "сливочное": ["maslo"],
    "подсолнечное": ["slnecnicovy olej"],
    "молоко": ["mlieko"],
    "курица": ["kurac"],
    "куриная": ["kurac"],
    "куриное": ["kurac"],
    "грудка": ["kuracie prsia"],
    "филе": ["prsia", "filet"],
    "свинина": ["bravc"],
    "говядина": ["hovadz"],
    "сыр": ["syr", "eidam", "gouda", "emental"],
    "яйца": ["vajcia"],
    "яйцо": ["vajcia"],
    "творог": ["tvaroh"],
    "сметана": ["smotana"],
    "йогурт": ["jogurt"],
    "хлеб": ["chlieb"],
    "бананы": ["banany"],
    "банан": ["banany"],
    "яблоки": ["jablk"],
    "яблоко": ["jablk"],
    "помидоры": ["paradajk"],
    "томаты": ["paradajk"],
    "огурцы": ["uhork"],
    "огурец": ["uhork"],
    "картофель": ["zemiaky"],
    "картошка": ["zemiaky"],
    "лук": ["cibul"],
    "чеснок": ["cesnak"],
    "кофе": ["kava", "espresso"],
    "чай": ["caj"],
    "сахар": ["cukor"],
    "мука": ["muka"],
    "рис": ["ryza"],
    "макароны": ["cestoviny", "spagety", "penne"],
    "спагетти": ["spagety"],
    "бумага": ["toaletny papier", "utierk"],
    "туалетная": ["toaletny papier"],
    "порошок": ["praci"],
    "гель": ["gel", "praci"],
    "стирка": ["praci", "pranie"],
    "лосось": ["losos"],
    "рыба": ["ryb", "losos", "tuniak"],
    "колбаса": ["klobas", "salam"],
    "ветчина": ["sunka"],
    "шоколад": ["cokolad"],
    "вода": ["voda"],
    "сок": ["dzus"],
    "пиво": ["pivo"],
    "вино": ["vino"],
}


def expand_ru_to_sk_query(query: str) -> list[str]:
    """Expand a user query (Russian or Slovak) into normalized Slovak search substrings."""
    cleaned = query.strip().lower()
    if not cleaned:
        return []
    terms: list[str] = []
    # Check full query and individual words in RU->SK dictionary
    if cleaned in _RU_TO_SK_MAP:
        terms.extend(_RU_TO_SK_MAP[cleaned])
    words = re.split(r"[\s,;]+", cleaned)
    for w in words:
        if w in _RU_TO_SK_MAP:
            terms.extend(_RU_TO_SK_MAP[w])
        else:
            # Prefix match for Russian inflections (e.g. "яблоками", "молока", "куриную")
            for ru_key, sk_vals in _RU_TO_SK_MAP.items():
                if len(w) >= 4 and len(ru_key) >= 4 and w[:4] == ru_key[:4]:
                    terms.extend(sk_vals)
                    break

    # Always also include diacritic-stripped Latin query if user typed Slovak/ASCII
    if re.search(r"[a-z0-9]", strip_diacritics(cleaned)):
        terms.append(strip_diacritics(cleaned))

    return list(dict.fromkeys(t for t in terms if t))


