"""CLI entrypoint for Slovak supermarket flyer price comparison and PWA server."""

from __future__ import annotations

import argparse
import sys

import uvicorn

from src.db import OfferDatabase
from src.matcher import compare_watchlist, load_watchlist
from src.normalizer import strip_diacritics
from src.reporter import generate_reports
from src.service import export_static_bundle, run_scrape_pipeline


def _ensure_utf8_stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def cmd_run(use_cache: bool, max_pages_override: int | None) -> int:
    watchlist = load_watchlist()
    summary, deduped, md_path, html_path = run_scrape_pipeline(
        use_cache=use_cache,
        max_pages_override=max_pages_override,
        generate_static_reports=True,
    )
    _, plan = compare_watchlist(deduped, watchlist)

    print(f"Run completed: {summary.run_id}")
    print(f"Total unique offers: {summary.total_offers}")
    for st in summary.store_statuses:
        print(f"  - {st.store:10s}: {st.status:7s} | offers={st.offers_count:3d} | sources=({st.adapter})")
    print(f"Watchlist covered: {plan.items_covered}/{plan.total_items}")
    print(f"Markdown report: {md_path}")
    print(f"HTML report:     {html_path}")
    return 0


def cmd_report() -> int:
    watchlist = load_watchlist()
    with OfferDatabase() as db:
        latest = db.get_latest_run()
    if not latest:
        print("No saved runs found in data/letaky.db. Run 'python -m src.cli run' first.")
        return 1
    summary, offers = latest
    comparisons, plan = compare_watchlist(offers, watchlist)
    md_path, html_path = generate_reports(summary, comparisons, plan, offers)
    print(f"Regenerated reports for {summary.run_id} ({len(offers)} offers):")
    print(f"  Markdown: {md_path}")
    print(f"  HTML:     {html_path}")
    return 0


def cmd_inspect(query: str) -> int:
    q_norm = strip_diacritics(query)
    with OfferDatabase() as db:
        matches = db.search_offers(q_norm, limit=40)
    if not matches:
        print(f"No offers matching '{query}' found in latest run.")
        return 0
    print(f"Found {len(matches)} offer(s) matching '{query}':")
    for o in matches:
        pack = f"{o.pack_count}x{o.pack_value}{o.pack_unit}" if o.pack_value and o.pack_unit else "-"
        unit = f"{o.unit_price_eur:.2f} EUR/{o.unit_price_base}" if o.unit_price_eur else "-"
        loy = f"[{o.loyalty_program}]" if o.loyalty_program else ""
        print(
            f"  [{o.store:8s}] {o.effective_price_eur:5.2f} EUR | unit={unit:14s} | "
            f"pack={pack:10s} | {o.raw_name[:60]} {loy} ({o.source_name})"
        )
    return 0


def cmd_serve(host: str, port: int) -> int:
    print(f"Starting SK Letaky PWA server at http://{host}:{port} (local: http://127.0.0.1:{port})")
    uvicorn.run("src.api:app", host=host, port=port, reload=False)
    return 0


def cmd_export_static() -> int:
    out_path = export_static_bundle()
    print(f"Exported static PWA data bundle: {out_path}")
    return 0


def main() -> int:
    _ensure_utf8_stdout()
    parser = argparse.ArgumentParser(description="SK Letaky Price Comparison Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Fetch latest offers, store in SQLite, and generate reports")
    run_p.add_argument("--no-cache", action="store_true", help="Bypass local HTML cache")
    run_p.add_argument("--max-pages", type=int, default=None, help="Override Zlacnene max pages per store")

    sub.add_parser("report", help="Regenerate reports from latest saved DB run")
    sub.add_parser("export-static", help="Export latest DB run into web/data/latest.json")

    insp_p = sub.add_parser("inspect", help="Search parsed offers in latest DB run")
    insp_p.add_argument("query", help="Product keyword to search (Slovak without/with diacritics)")

    serve_p = sub.add_parser("serve", help="Start FastAPI + PWA web server")
    serve_p.add_argument("--host", default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    serve_p.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")

    args = parser.parse_args()
    if args.command == "run":
        return cmd_run(use_cache=not args.no_cache, max_pages_override=args.max_pages)
    if args.command == "report":
        return cmd_report()
    if args.command == "export-static":
        return cmd_export_static()
    if args.command == "inspect":
        return cmd_inspect(args.query)
    if args.command == "serve":
        return cmd_serve(host=args.host, port=args.port)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
