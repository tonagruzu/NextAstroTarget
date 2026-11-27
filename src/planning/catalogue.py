"""Read catalogue object characteristics for strategy derivation."""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CatalogueObject:
    name: str
    object_type: str = ""
    subtype: str = ""
    classification: str = ""
    size_arcmin: Optional[float] = None
    ra_deg: Optional[float] = None
    dec_deg: Optional[float] = None
    magnitude: Optional[float] = None
    surface_brightness: Optional[float] = None
    inclination: Optional[float] = None
    rating: int = 0
    notes: str = ""

    def text(self) -> str:
        return " ".join(
            part.lower()
            for part in (self.object_type, self.subtype, self.classification)
            if part
        )


def _float(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _rating(value) -> int:
    if value is None:
        return 0
    match = next((char for char in str(value) if char.isdigit()), None)
    return int(match) if match else 0


def load_catalogue(db_path: Path | str) -> Dict[str, CatalogueObject]:
    """Load the fields used by the derivation engine from ``Main``."""
    db_path = Path(db_path)
    try:
        with sqlite3.connect(db_path) as connection:
            connection.row_factory = sqlite3.Row
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(Main)")
            }
            surface_column = "Dec. Range" if "Dec. Range" in columns else "Unnamed: 20"
            query = f"""
                SELECT
                    [Imm Deep Sky Compendium -  2023 - 4th Edition] AS name,
                    [Unnamed: 3] AS object_type,
                    [Unnamed: 4] AS subtype,
                    [Unnamed: 5] AS classification,
                    [Unnamed: 6] AS size_arcmin,
                    [Unnamed: 12] AS ra_deg,
                    [Unnamed: 14] AS dec_deg,
                    [Unnamed: 9] AS rating,
                    [Quick Start Guide] AS notes,
                    [Unnamed: 19] AS magnitude,
                    [{surface_column}] AS surface_brightness,
                    [Unnamed: 21] AS inclination
                FROM Main
                WHERE [Imm Deep Sky Compendium -  2023 - 4th Edition] IS NOT NULL
            """
            rows = connection.execute(query).fetchall()
    except sqlite3.Error as exc:
        logger.error("Could not load catalogue characteristics: %s", exc)
        return {}

    result: Dict[str, CatalogueObject] = {}
    for row in rows:
        name = str(row["name"]).strip()
        if not name:
            continue
        result[name] = CatalogueObject(
            name=name,
            object_type=str(row["object_type"] or "").strip(),
            subtype=str(row["subtype"] or "").strip(),
            classification=str(row["classification"] or "").strip(),
            size_arcmin=_float(row["size_arcmin"]),
            ra_deg=_float(row["ra_deg"]),
            dec_deg=_float(row["dec_deg"]),
            magnitude=_float(row["magnitude"]),
            surface_brightness=_float(row["surface_brightness"]),
            inclination=_float(row["inclination"]),
            rating=_rating(row["rating"]),
            notes=str(row["notes"] or "").strip(),
        )
    logger.info("Loaded characteristics for %d catalogue objects", len(result))
    return result
