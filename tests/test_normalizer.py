"""Unit tests for Slovak price, pack-size, loyalty, and unit-price normalization."""

from src.normalizer import (
    classify_category,
    compute_effective_and_unit_price,
    detect_loyalty_program,
    expand_ru_to_sk_query,
    parse_pack_size,
    parse_price_eur,
    parse_printed_unit_price,
    parse_sk_date_range,
    strip_diacritics,
)


def test_strip_diacritics() -> None:
    assert strip_diacritics("Kuracie prsné rezne čerstvé") == "kuracie prsne rezne cerstve"
    assert strip_diacritics("Mlieko 1,5 %   trvanlivé") == "mlieko 1,5 % trvanlive"


def test_parse_price_eur() -> None:
    assert parse_price_eur("2,99 €") == 2.99
    assert parse_price_eur("0,89€") == 0.89
    assert parse_price_eur("12.49") == 12.49
    assert parse_price_eur(None) is None


def test_parse_pack_size_single_and_multipack() -> None:
    p1 = parse_pack_size("Kuracie prsia 500 g")
    assert p1 is not None
    assert p1.pack_value == 500.0
    assert p1.pack_unit == "g"
    assert p1.base_quantity == 0.5
    assert p1.base_unit == "kg"

    p2 = parse_pack_size("Minerálna voda 6 × 1,5 l")
    assert p2 is not None
    assert p2.pack_count == 6
    assert p2.pack_value == 1.5
    assert p2.base_quantity == 9.0
    assert p2.base_unit == "l"

    p3 = parse_pack_size("Pivo 6x0,33l plech")
    assert p3 is not None
    assert p3.pack_count == 6
    assert abs(p3.base_quantity - 1.98) < 1e-6
    assert p3.base_unit == "l"

    p4 = parse_pack_size("Vajcia slepačie 10 ks")
    assert p4 is not None
    assert p4.base_quantity == 10.0
    assert p4.base_unit == "ks"


def test_parse_printed_unit_price() -> None:
    assert parse_printed_unit_price("1 kg = 5,98 €") == (5.98, "kg")
    assert parse_printed_unit_price("Cena za 1 l = 1,19 €") == (1.19, "l")
    assert parse_printed_unit_price("4,50 €/kg") == (4.5, "kg")


def test_detect_loyalty_program() -> None:
    assert detect_loyalty_program("Cena s Clubcard 2,49 €", "tesco") == "Clubcard"
    assert detect_loyalty_program("Akcia Lidl Plus", "lidl") == "Lidl Plus"
    assert detect_loyalty_program("S Kaufland Card -25%", "kaufland") == "Kaufland Card"
    assert detect_loyalty_program("Billa Bonus karta", "billa") == "Billa Bonus"
    assert detect_loyalty_program("S kartou lacnejšie", "tesco") == "Clubcard"


def test_compute_effective_and_mismatch() -> None:
    pack = parse_pack_size("Maslo 250 g")
    eff, unit, base, mismatch = compute_effective_and_unit_price(
        price_regular=3.49,
        price_promo=2.49,
        price_loyalty=1.99,
        loyalty_program="Clubcard",
        pack_info=pack,
        printed_unit_price=7.96,
        printed_unit_base="kg",
        owned_loyalty_cards={"Clubcard"},
    )
    assert eff == 1.99
    assert unit == 7.96
    assert base == "kg"
    assert mismatch is False

    # Now test mismatch when printed price contradicts computed price
    _, _, _, mismatch_bad = compute_effective_and_unit_price(
        price_regular=3.49,
        price_promo=2.49,
        price_loyalty=None,
        loyalty_program=None,
        pack_info=pack,
        printed_unit_price=4.00,
        printed_unit_base="kg",
    )
    assert mismatch_bad is True


def test_slovak_piece_units_lp_and_dates() -> None:
    p_eggs = parse_pack_size("Čerstvé vajcia „M“, 30 kusov podstielkový chov")
    assert p_eggs is not None
    assert p_eggs.base_quantity == 30.0
    assert p_eggs.base_unit == "ks"

    p_tp = parse_pack_size("Toaletný papier, 20 kotúčikov, 3-vrstvový (kotúčik = 0, 35) (LP: 1 kotúčik = 0, 32)")
    assert p_tp is not None
    assert p_tp.base_quantity == 20.0
    assert p_tp.base_unit == "ks"
    assert detect_loyalty_program("Toaletný papier (LP: 1 kotúčik = 0, 32)", "lidl") == "Lidl Plus"
    assert parse_printed_unit_price("Toaletný papier (LP: 1 kotúčik = 0, 32)") == (0.32, "ks")

    assert parse_sk_date_range("30.11.2026 - 06.12.2026") == ("2026-11-30", "2026-12-06")
    assert parse_sk_date_range("30.11. - 6.12.2026") == ("2026-11-30", "2026-12-06")
    assert parse_sk_date_range("28.12. - 3.1.2027") == ("2026-12-28", "2027-01-03")


def test_classify_category_and_ru_sk_expansion() -> None:
    assert classify_category("trvanlive mlieko 1,5 %") == "dairy"
    assert classify_category("kuracie prsia chladené") == "meat"
    assert classify_category("cervene jablka sypane") == "produce"
    assert classify_category("toaletny papier 20 kotucikov") == "household"

    assert "maslo" in expand_ru_to_sk_query("масло")
    assert "mlieko" in expand_ru_to_sk_query("молоко")
    assert "kurac" in expand_ru_to_sk_query("куриная")
    assert expand_ru_to_sk_query("eidam") == ["eidam"]


def test_kraj_3_decimal_unit_prices_loyalty_and_dates() -> None:
    assert parse_price_eur("13,980 €", precision=3) == 13.98
    assert parse_price_eur("0,875 €", precision=3) == 0.875
    assert parse_printed_unit_price("1 kg = 13,980 €") == (13.98, "kg")
    assert parse_printed_unit_price("1 l = 0,875 €") == (0.875, "l")
    assert parse_printed_unit_price("1 kg = 4,980 € s kartou KRAJ") == (4.98, "kg")
    assert detect_loyalty_program("1 kg = 4,980 € s kartou KRAJ", "kraj") == "Karta KRAJ"
    assert parse_sk_date_range("Ponuka platí od 3. 12. do 9. 12. 2026") == ("2026-12-03", "2026-12-09")
    assert classify_category("rajciaky cherry 500 g") == "produce"


