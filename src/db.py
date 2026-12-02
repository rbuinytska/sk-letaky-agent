"""SQLite storage for flyer runs and normalized offers."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from src.models import Offer, RunSummary

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    total_offers INTEGER NOT NULL,
    store_statuses_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    store TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_url TEXT NOT NULL,
    raw_name TEXT NOT NULL,
    normalized_name TEXT NOT NULL,
    pack_value REAL,
    pack_unit TEXT,
    pack_count INTEGER NOT NULL DEFAULT 1,
    price_regular_eur REAL,
    price_promo_eur REAL,
    price_loyalty_eur REAL,
    loyalty_program TEXT,
    effective_price_eur REAL NOT NULL,
    printed_unit_price_eur REAL,
    printed_unit_price_base TEXT,
    unit_price_eur REAL,
    unit_price_base TEXT,
    unit_price_mismatch INTEGER NOT NULL DEFAULT 0,
    valid_from TEXT,
    valid_to TEXT,
    fetched_at TEXT NOT NULL,
    category TEXT,
    promo_note TEXT,
    image_url TEXT,
    UNIQUE(run_id, store, normalized_name, effective_price_eur, pack_value, pack_unit)
);

CREATE INDEX IF NOT EXISTS idx_offers_run_store ON offers(run_id, store);
CREATE INDEX IF NOT EXISTS idx_offers_norm_name ON offers(normalized_name);

CREATE TABLE IF NOT EXISTS user_state (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


class OfferDatabase:
    """Thin SQLite persistence layer for offers and historical medians."""

    def __init__(self, db_path: str | Path = "data/letaky.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(offers)").fetchall()}
        if "image_url" not in cols:
            self._conn.execute("ALTER TABLE offers ADD COLUMN image_url TEXT")
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> OfferDatabase:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def save_run(self, summary: RunSummary, offers: list[Offer]) -> None:
        """Persist a completed run and its deduplicated offers."""
        cur = self._conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO runs (run_id, started_at, finished_at, total_offers, store_statuses_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                summary.run_id,
                summary.started_at,
                summary.finished_at,
                summary.total_offers,
                json.dumps([s.model_dump() for s in summary.store_statuses], ensure_ascii=False),
            ),
        )
        for offer in offers:
            cur.execute(
                """
                INSERT OR IGNORE INTO offers (
                    run_id, store, source_name, source_url, raw_name, normalized_name,
                    pack_value, pack_unit, pack_count,
                    price_regular_eur, price_promo_eur, price_loyalty_eur, loyalty_program,
                    effective_price_eur, printed_unit_price_eur, printed_unit_price_base,
                    unit_price_eur, unit_price_base, unit_price_mismatch,
                    valid_from, valid_to, fetched_at, category, promo_note, image_url
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.run_id,
                    offer.store,
                    offer.source_name,
                    offer.source_url,
                    offer.raw_name,
                    offer.normalized_name,
                    offer.pack_value,
                    offer.pack_unit,
                    offer.pack_count,
                    offer.price_regular_eur,
                    offer.price_promo_eur,
                    offer.price_loyalty_eur,
                    offer.loyalty_program,
                    offer.effective_price_eur,
                    offer.printed_unit_price_eur,
                    offer.printed_unit_price_base,
                    offer.unit_price_eur,
                    offer.unit_price_base,
                    int(offer.unit_price_mismatch),
                    offer.valid_from,
                    offer.valid_to,
                    offer.fetched_at,
                    offer.category,
                    offer.promo_note,
                    offer.image_url,
                ),
            )
        self._conn.commit()

    def get_latest_run(self) -> tuple[RunSummary, list[Offer]] | None:
        """Return the most recent RunSummary and all its offers."""
        row = self._conn.execute(
            "SELECT * FROM runs ORDER BY finished_at DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None

        statuses = json.loads(row["store_statuses_json"])
        summary = RunSummary(
            run_id=row["run_id"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            total_offers=row["total_offers"],
            store_statuses=statuses,
        )
        offer_rows = self._conn.execute(
            "SELECT * FROM offers WHERE run_id = ? ORDER BY store, effective_price_eur",
            (summary.run_id,),
        ).fetchall()
        offers = [self._row_to_offer(r) for r in offer_rows]
        return summary, offers

    def search_offers(self, query_norm: str, run_id: str | None = None, limit: int = 50) -> list[Offer]:
        """Search offers in the latest (or specified) run by normalized substring."""
        if run_id is None:
            latest = self._conn.execute(
                "SELECT run_id FROM runs ORDER BY finished_at DESC LIMIT 1"
            ).fetchone()
            if not latest:
                return []
            run_id = latest["run_id"]

        rows = self._conn.execute(
            """
            SELECT * FROM offers
            WHERE run_id = ? AND normalized_name LIKE ?
            ORDER BY COALESCE(unit_price_eur, effective_price_eur) ASC
            LIMIT ?
            """,
            (run_id, f"%{query_norm}%", limit),
        ).fetchall()
        return [self._row_to_offer(r) for r in rows]

    def get_historical_median(self, keyword_norm: str, unit_base: str | None = None) -> float | None:
        """Compute historical median price for offers matching a normalized keyword across past runs."""
        if unit_base:
            rows = self._conn.execute(
                """
                SELECT unit_price_eur FROM offers
                WHERE normalized_name LIKE ? AND unit_price_base = ? AND unit_price_eur IS NOT NULL
                ORDER BY fetched_at DESC LIMIT 200
                """,
                (f"%{keyword_norm}%", unit_base),
            ).fetchall()
            vals = [float(r["unit_price_eur"]) for r in rows if r["unit_price_eur"]]
        else:
            rows = self._conn.execute(
                """
                SELECT effective_price_eur FROM offers
                WHERE normalized_name LIKE ?
                ORDER BY fetched_at DESC LIMIT 200
                """,
                (f"%{keyword_norm}%",),
            ).fetchall()
            vals = [float(r["effective_price_eur"]) for r in rows if r["effective_price_eur"]]

        if len(vals) < 3:
            return None
        return round(float(median(vals)), 2)

    def get_user_state(self, key: str, default: Any = None) -> Any:
        """Retrieve a persisted JSON value from user_state table."""
        row = self._conn.execute(
            "SELECT value_json FROM user_state WHERE key = ?",
            (key,),
        ).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except json.JSONDecodeError:
            return default

    def set_user_state(self, key: str, value: Any) -> None:
        """Upsert a JSON-serializable value into user_state table."""
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._conn.execute(
            """
            INSERT INTO user_state (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), now),
        )
        self._conn.commit()

    def get_all_user_settings(
        self, default_stores: list[str], default_cards: list[str]
    ) -> dict[str, Any]:
        """Return merged user settings for the PWA."""
        return {
            "enabled_stores": self.get_user_state("enabled_stores", default_stores),
            "owned_loyalty_cards": self.get_user_state("owned_loyalty_cards", default_cards),
            "basket_selected": self.get_user_state("basket_selected", None),
            "shopping_checked": self.get_user_state("shopping_checked", {}),
            "price_targets": self.get_user_state("price_targets", {}),
        }

    @staticmethod
    def _row_to_offer(row: sqlite3.Row) -> Offer:
        return Offer(
            store=row["store"],
            source_name=row["source_name"],
            source_url=row["source_url"],
            raw_name=row["raw_name"],
            normalized_name=row["normalized_name"],
            pack_value=row["pack_value"],
            pack_unit=row["pack_unit"],
            pack_count=row["pack_count"],
            price_regular_eur=row["price_regular_eur"],
            price_promo_eur=row["price_promo_eur"],
            price_loyalty_eur=row["price_loyalty_eur"],
            loyalty_program=row["loyalty_program"],
            effective_price_eur=row["effective_price_eur"],
            printed_unit_price_eur=row["printed_unit_price_eur"],
            printed_unit_price_base=row["printed_unit_price_base"],
            unit_price_eur=row["unit_price_eur"],
            unit_price_base=row["unit_price_base"],
            unit_price_mismatch=bool(row["unit_price_mismatch"]),
            valid_from=row["valid_from"],
            valid_to=row["valid_to"],
            fetched_at=row["fetched_at"],
            category=row["category"],
            promo_note=row["promo_note"],
            image_url=row["image_url"] if "image_url" in row.keys() else None,
        )
