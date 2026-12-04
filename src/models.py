"""Data models for supermarket offers and run summaries."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


StoreId = Literal["lidl", "kaufland", "tesco", "billa", "kraj"]


class Offer(BaseModel):
    """Normalized promotional offer extracted from a flyer or store feed."""

    store: str
    source_name: str
    source_url: str
    raw_name: str
    normalized_name: str

    pack_value: float | None = None
    pack_unit: str | None = None
    pack_count: int = 1

    price_regular_eur: float | None = None
    price_promo_eur: float | None = None
    price_loyalty_eur: float | None = None
    loyalty_program: str | None = None
    effective_price_eur: float

    printed_unit_price_eur: float | None = None
    printed_unit_price_base: str | None = None
    unit_price_eur: float | None = None
    unit_price_base: str | None = None
    unit_price_mismatch: bool = False

    valid_from: str | None = None
    valid_to: str | None = None
    fetched_at: str
    category: str | None = None
    promo_note: str | None = None
    image_url: str | None = None


class StoreRunStatus(BaseModel):
    """Per-store execution status for a scrape run."""

    store: str
    adapter: str
    status: Literal["ok", "partial", "failed"]
    offers_count: int = 0
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)


class RunSummary(BaseModel):
    """Summary of a full scrape/parse/store run."""

    run_id: str
    started_at: str
    finished_at: str
    total_offers: int
    store_statuses: list[StoreRunStatus]
