"""Adapters for Slovak supermarket flyer and promotional offer sources."""

from src.adapters.kimbino import KimbinoAdapter
from src.adapters.kompaszliav import KompasZliavAdapter
from src.adapters.kraj import KrajAdapter
from src.adapters.zlacnene import ZlacneneAdapter

__all__ = ["KimbinoAdapter", "KompasZliavAdapter", "KrajAdapter", "ZlacneneAdapter"]
