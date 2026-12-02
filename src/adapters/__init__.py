"""Adapters for Slovak supermarket flyer and promotional offer sources."""

from src.adapters.kimbino import KimbinoAdapter
from src.adapters.kompaszliav import KompasZliavAdapter
from src.adapters.zlacnene import ZlacneneAdapter

__all__ = ["KimbinoAdapter", "KompasZliavAdapter", "ZlacneneAdapter"]
