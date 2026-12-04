"""Markdown and HTML weekly price-comparison report generator."""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

from src.matcher import BasketPlan, WatchlistComparison
from src.models import Offer, RunSummary


STORE_DISPLAY = {
    "lidl": "Lidl",
    "kaufland": "Kaufland",
    "tesco": "Tesco",
    "billa": "Billa",
    "kraj": "Kraj",
}


def _fmt_price(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val:.2f} €".replace(".", ",")


def _fmt_unit(offer: Offer) -> str:
    if offer.unit_price_eur is not None and offer.unit_price_base:
        warn = " ⚠️" if offer.unit_price_mismatch else ""
        return f"{_fmt_price(offer.unit_price_eur)}/{offer.unit_price_base}{warn}"
    return "—"


def _fmt_pack(offer: Offer) -> str:
    if offer.pack_value is not None and offer.pack_unit:
        val = int(offer.pack_value) if offer.pack_value.is_integer() else offer.pack_value
        if offer.pack_count > 1:
            return f"{offer.pack_count}×{val} {offer.pack_unit}"
        return f"{val} {offer.pack_unit}"
    return "—"


def _fmt_loyalty(offer: Offer) -> str:
    if offer.price_loyalty_eur is not None and offer.effective_price_eur == offer.price_loyalty_eur:
        prog = offer.loyalty_program or "Карта"
        return f"🪪 {prog}"
    if offer.loyalty_program:
        return f"🪪 {offer.loyalty_program}"
    return "Нет"


def _fmt_dates(offer: Offer) -> str:
    if offer.valid_from and offer.valid_to:
        return f"{offer.valid_from} – {offer.valid_to}"
    if offer.valid_to:
        return f"до {offer.valid_to}"
    return "—"


def generate_reports(
    summary: RunSummary,
    comparisons: list[WatchlistComparison],
    plan: BasketPlan,
    all_offers: list[Offer],
    output_dir: str | Path = "reports",
) -> tuple[Path, Path]:
    """Generate Markdown and standalone HTML weekly reports."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now().strftime("%Y-%m-%d")
    md_path = out_dir / f"report_{date_tag}.md"
    html_path = out_dir / f"report_{date_tag}.html"

    md_content = _build_markdown(summary, comparisons, plan, all_offers)
    html_content = _build_html(summary, comparisons, plan, all_offers)

    md_path.write_text(md_content, encoding="utf-8")
    html_path.write_text(html_content, encoding="utf-8")
    return md_path, html_path


def _build_markdown(
    summary: RunSummary,
    comparisons: list[WatchlistComparison],
    plan: BasketPlan,
    all_offers: list[Offer],
) -> str:
    lines: list[str] = []
    lines.append(f"# Еженедельный отчёт по ценам в супермаркетах Словакии ({summary.finished_at[:10]})")
    lines.append("")
    lines.append(f"- **Запуск ID:** `{summary.run_id}`")
    lines.append(f"- **Всего распарсено предложений:** {summary.total_offers}")
    lines.append(f"- **Покрытие корзины:** {plan.items_covered} из {plan.total_items} позиций")
    lines.append("")

    # 1. Watchlist comparison table
    lines.append("## 1. Где дешевле всего по вашей корзине")
    lines.append("")
    lines.append("| Продукт | Лучший магазин | Товар (оригинал) | Фасовка | Цена за уп. | Цена за ед. | Карта лояльности | Действует | 2-е место |")
    lines.append("|---|---|---|---|---|---|---|---|---|")

    for comp in comparisons:
        if not comp.best:
            lines.append(f"| {comp.item.name_ru} | — | *Не найдено в текущих акциях* | — | — | — | — | — | — |")
            continue
        b = comp.best.offer
        store_lbl = STORE_DISPLAY.get(b.store, b.store)
        second_lbl = "—"
        if comp.runner_up:
            r = comp.runner_up.offer
            r_store = STORE_DISPLAY.get(r.store, r.store)
            r_price = _fmt_unit(r) if r.unit_price_eur else _fmt_price(r.effective_price_eur)
            second_lbl = f"{r_store}: {r_price}"

        lines.append(
            f"| {comp.item.name_ru} | **{store_lbl}** | {b.raw_name} | {_fmt_pack(b)} | "
            f"{_fmt_price(b.effective_price_eur)} | **{_fmt_unit(b)}** | {_fmt_loyalty(b)} | "
            f"{_fmt_dates(b)} | {second_lbl} |"
        )

    lines.append("")

    # 2. Store basket optimization
    lines.append("## 2. Оптимальный маршрут закупки (по найденным позициям)")
    lines.append("")
    if plan.single_store_totals:
        lines.append("### Если идти в один магазин:")
        sorted_single = sorted(
            plan.single_store_totals.items(),
            key=lambda kv: (-kv[1][0], kv[1][1]),
        )
        for st, (cnt, total) in sorted_single:
            lines.append(
                f"- **{STORE_DISPLAY.get(st, st)}**: покрыто {cnt}/{plan.total_items} позиций, сумма (по 1 ед./кг/л) ≈ **{_fmt_price(total)}**"
            )
    if plan.best_two_stores:
        (s1, s2), cnt2, total2 = plan.best_two_stores
        lines.append("")
        lines.append(
            f"### Оптимальная связка из 2 магазинов:\n"
            f"- **{STORE_DISPLAY.get(s1, s1)} + {STORE_DISPLAY.get(s2, s2)}**: "
            f"покрыто **{cnt2}/{plan.total_items}** позиций, сумма ≈ **{_fmt_price(total2)}**"
        )
    lines.append("")

    # 3. Top percentage discounts across all offers
    discounted = [
        o for o in all_offers
        if o.price_regular_eur and o.price_regular_eur > o.effective_price_eur
    ]
    discounted.sort(
        key=lambda o: (o.price_regular_eur - o.effective_price_eur) / o.price_regular_eur,
        reverse=True,
    )
    lines.append("## 3. Топ-15 самых больших скидок недели (по % от обычной цены)")
    lines.append("")
    if discounted:
        lines.append("| Магазин | Товар | Обычная | Акция | Скидка | За ед. | Карта |")
        lines.append("|---|---|---|---|---|---|---|")
        for o in discounted[:15]:
            pct = round((o.price_regular_eur - o.effective_price_eur) / o.price_regular_eur * 100)
            lines.append(
                f"| {STORE_DISPLAY.get(o.store, o.store)} | {o.raw_name} | "
                f"{_fmt_price(o.price_regular_eur)} | **{_fmt_price(o.effective_price_eur)}** | "
                f"-{pct}% | {_fmt_unit(o)} | {_fmt_loyalty(o)} |"
            )
    else:
        lines.append("*Обычные (зачёркнутые) цены не были указаны в источниках этого прогона.*")
    lines.append("")

    # 4. Health & Parsing Diagnostics
    lines.append("## 4. Статус парсинга и предупреждения")
    lines.append("")
    mismatches = sum(1 for o in all_offers if o.unit_price_mismatch)
    lines.append(f"- Расхождений расчётной и напечатанной цены за ед. (>15%): **{mismatches}**")
    lines.append(
        "- *Примечание о картах лояльности:* агрегаторы показывают основную акционную цену "
        "и маркируют карты (`Lidl Plus`, `Clubcard`, `Kaufland Card`, `Billa Bonus`, `Karta KRAJ`), "
        "если метка присутствует в тексте карточки; скидки, нарисованные только на картинке, "
        "могут отображаться без бейджа карты."
    )
    for st in summary.store_statuses:
        icon = "✅" if st.status == "ok" else ("⚠️" if st.status == "partial" else "❌")
        err = f" — ошибка: `{st.error}`" if st.error else ""
        lines.append(
            f"- {icon} **{STORE_DISPLAY.get(st.store, st.store)}** (`{st.adapter}`): "
            f"{st.status}, позиций: **{st.offers_count}**{err}"
        )
        for w in st.warnings:
            lines.append(f"  - ⚠️ {w}")

    lines.append("")
    return "\n".join(lines)


def _build_html(
    summary: RunSummary,
    comparisons: list[WatchlistComparison],
    plan: BasketPlan,
    all_offers: list[Offer],
) -> str:
    rows_html: list[str] = []
    for comp in comparisons:
        if not comp.best:
            rows_html.append(
                f"<tr class='missing'><td>{html.escape(comp.item.name_ru)}</td>"
                f"<td colspan='8'>Не найдено в текущих акциях</td></tr>"
            )
            continue
        b = comp.best.offer
        st_name = STORE_DISPLAY.get(b.store, b.store)
        second = "—"
        if comp.runner_up:
            r = comp.runner_up.offer
            r_price = _fmt_unit(r) if r.unit_price_eur else _fmt_price(r.effective_price_eur)
            second = f"{STORE_DISPLAY.get(r.store, r.store)}: {r_price}"
        rows_html.append(
            f"<tr>"
            f"<td><strong>{html.escape(comp.item.name_ru)}</strong></td>"
            f"<td><span class='badge store-{html.escape(b.store)}'>{html.escape(st_name)}</span></td>"
            f"<td>{html.escape(b.raw_name)}</td>"
            f"<td>{html.escape(_fmt_pack(b))}</td>"
            f"<td>{html.escape(_fmt_price(b.effective_price_eur))}</td>"
            f"<td><strong>{html.escape(_fmt_unit(b))}</strong></td>"
            f"<td>{html.escape(_fmt_loyalty(b))}</td>"
            f"<td>{html.escape(_fmt_dates(b))}</td>"
            f"<td>{html.escape(second)}</td>"
            f"</tr>"
        )

    status_items = []
    for st in summary.store_statuses:
        err = f" ({html.escape(st.error)})" if st.error else ""
        status_items.append(
            f"<li><strong>{html.escape(STORE_DISPLAY.get(st.store, st.store))}</strong>: "
            f"{html.escape(st.status)}, {st.offers_count} позиций{err}</li>"
        )

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Отчёт по ценам SK ({html.escape(summary.finished_at[:10])})</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px; color: #1f2937; background: #f9fafb; }}
  h1, h2 {{ color: #111827; }}
  .meta {{ display: flex; gap: 20px; margin-bottom: 20px; flex-wrap: wrap; }}
  .card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 16px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; overflow: hidden; }}
  th, td {{ padding: 10px 12px; border-bottom: 1px solid #e5e7eb; text-align: left; font-size: 14px; }}
  th {{ background: #f3f4f6; font-weight: 600; }}
  tr.missing td {{ color: #9ca3af; font-style: italic; }}
  .badge {{ padding: 3px 8px; border-radius: 12px; font-weight: 600; font-size: 12px; color: #fff; }}
  .store-lidl {{ background: #0050aa; }}
  .store-kaufland {{ background: #e10915; }}
  .store-tesco {{ background: #00539f; }}
  .store-billa {{ background: #d97706; }}
  .store-kraj {{ background: #15803d; }}
</style>
</head>
<body>
  <h1>Словакия: сравнение цен по летакaм ({html.escape(summary.finished_at[:10])})</h1>
  <div class="meta">
    <div class="card">Всего предложений: <strong>{summary.total_offers}</strong></div>
    <div class="card">Найдено из корзины: <strong>{plan.items_covered} / {plan.total_items}</strong></div>
  </div>
  <h2>Корзина покупок — лучшие цены</h2>
  <table>
    <thead>
      <tr>
        <th>Продукт</th><th>Магазин</th><th>Товар</th><th>Фасовка</th>
        <th>Цена</th><th>За ед.</th><th>Карта</th><th>Действует</th><th>2-е место</th>
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
  <h2>Статус источников</h2>
  <ul>{"".join(status_items)}</ul>
</body>
</html>
"""
