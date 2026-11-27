"""Import per-target imaging strategy from the Katalog workbook.

The workbook is a user artifact with Polish headers and one row per target per
month. Rows are matched to catalogue objects by designation, alternative ID or
nickname; unmatched and ambiguous rows are reported rather than guessed.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import openpyxl

from src.database.planning_repository import PlanningRepository
from src.planning.models import ImagingProfile, PhaseBudget

logger = logging.getLogger(__name__)

_REPLACEMENTS = str.maketrans(
    {
        "ł": "l",
        "Ł": "L",
        "ó": "o",
        "Ó": "O",
        "ą": "a",
        "Ą": "A",
        "ę": "e",
        "Ę": "E",
        "ś": "s",
        "Ś": "S",
        "ź": "z",
        "Ź": "Z",
        "ż": "z",
        "Ż": "Z",
        "ć": "c",
        "Ć": "C",
        "ń": "n",
        "Ń": "N",
    }
)

HEADER_MATCHERS = {
    "catalog": ("katalog",),
    "display_name": ("nazwaobiektu",),
    "rating": ("ocena",),
    "nb_filters": ("rekomendacjafiltrow",),
    "nb_proportion": ("proporcjanb",),
    "ha_share": ("udzialha",),
    "hdr_notes": ("wskazaniahdr",),
    "nb_frame_seconds": ("klatkanb",),
    "nb_integration_hours": ("integracjanb",),
    "nb_ha_oiii_hours": ("czasha",),
    "nb_sii_oiii_hours": ("czassii",),
    "rgb_frame_seconds": ("klatkauv",),
    "rgb_phase_minutes": ("czasuv",),
    "total_hours": ("lacznyczas",),
    "rationale": ("uzasadnienie",),
    "session_notes": ("uwagisesyjne",),
}


class ProfileImportError(ValueError):
    """Raised when the workbook cannot be read or recognised."""


@dataclass(frozen=True)
class ImportSummary:
    imported: int
    matched_rows: int
    unmatched_rows: int
    ambiguous: int
    source_file: str
    unmatched: Tuple[str, ...] = ()


@dataclass
class _Row:
    catalog: str
    display_name: str
    values: Dict[str, object] = field(default_factory=dict)


def _norm(text: object) -> str:
    text = "" if text is None else str(text)
    text = unicodedata.normalize("NFKD", text.translate(_REPLACEMENTS))
    text = "".join(char for char in text if not unicodedata.combining(char))
    return text.upper()


def _norm_header(text: object) -> str:
    return re.sub(r"[^A-Z0-9]", "", _norm(text))


def canonical_key(text: object) -> Optional[str]:
    """Canonical designation key, e.g. ``IC 0434`` -> ``IC434``."""
    if text is None:
        return None
    value = _norm(text)
    value = value.replace("–", "-").replace("—", "-").replace("−", "-")
    value = re.sub(r"\([^)]*\)", " ", value)
    value = re.sub(r"[^A-Z0-9\- ]", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    if not value:
        return None

    match = re.fullmatch(r"([A-Z]+)\s*[-/]\s*0*(\d+)\s*[-/]\s*0*(\d+)", value)
    if match:
        return f"{match.group(1)}{int(match.group(2))}-{int(match.group(3))}"
    match = re.fullmatch(r"([A-Z]+)\s*-?\s*0*(\d+)\s*([A-Z]?)", value)
    if match:
        return f"{match.group(1)}{int(match.group(2))}{match.group(3)}"
    return value.replace(" ", "")


def split_designations(text: object) -> List[str]:
    """Split a multi-designation cell into individual canonical keys."""
    if text is None:
        return []
    raw = str(text)
    parts = re.split(r"[+,/&]", raw)
    keys = []
    prefix = None
    for part in parts:
        key = canonical_key(part)
        if not key:
            continue
        if key[0].isdigit() and prefix:
            key = f"{prefix}{key}"
        if key[0].isalpha():
            match = re.match(r"[A-Z]+", key)
            prefix = match.group(0) if match else prefix
        keys.append(key)
    return keys


def nickname_key(text: object) -> Optional[str]:
    if text is None:
        return None
    value = re.sub(r"\s+", " ", _norm(text)).strip()
    return value or None


def build_lookup(
    entries: Iterable[Tuple[str, object, object]]
) -> Tuple[Dict[str, set[str]], Dict[str, set[str]], Dict[str, set[str]]]:
    """Build designation, nickname and primary-name lookups from catalogue rows."""
    by_designation: Dict[str, set[str]] = {}
    by_nickname: Dict[str, set[str]] = {}
    primary: Dict[str, set[str]] = {}
    for name, nick, alt_ids in entries:
        if not name:
            continue
        name = str(name).strip()
        if not name:
            continue
        for key in split_designations(name):
            by_designation.setdefault(key, set()).add(name)
            primary.setdefault(key, set()).add(name)
        for key in split_designations(alt_ids):
            by_designation.setdefault(key, set()).add(name)
        nick_key = nickname_key(nick)
        if nick_key:
            by_nickname.setdefault(nick_key, set()).add(name)
    return by_designation, by_nickname, primary


def load_lookup(db_path: Path | str):
    """Read catalogue identifiers from the ``Main`` table."""
    try:
        with sqlite3.connect(db_path) as connection:
            rows = connection.execute(
                """
                SELECT
                    [Imm Deep Sky Compendium -  2023 - 4th Edition],
                    [Unnamed: 16],
                    [Unnamed: 17]
                FROM Main
                """
            ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("Could not read catalogue identifiers: %s", exc)
        rows = []
    return build_lookup(rows)


def _find_header_row(worksheet) -> Tuple[int, Dict[str, int]]:
    limit = min(worksheet.max_row, 20)
    for row_index in range(1, limit + 1):
        headers = {}
        for column in range(1, worksheet.max_column + 1):
            normalized = _norm_header(worksheet.cell(row_index, column).value).lower()
            if not normalized:
                continue
            for field_name, needles in HEADER_MATCHERS.items():
                if field_name in headers:
                    continue
                if any(needle in normalized for needle in needles):
                    headers[field_name] = column
        if "catalog" in headers and "nb_filters" in headers:
            return row_index, headers
    raise ProfileImportError(
        "No strategy header row found (expected 'Katalog' and 'Rekomendacja filtrów NB')"
    )


def _find_worksheet(workbook):
    for name in workbook.sheetnames:
        if name.upper().startswith("KATALOG DSO"):
            return workbook[name]
    raise ProfileImportError("No 'Katalog DSO' sheet found in the workbook")


def _to_float(value) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def _to_int(value) -> Optional[int]:
    number = _to_float(value)
    if number is None:
        return None
    return int(round(number))


def _to_rating(value) -> Optional[int]:
    if value is None:
        return None
    match = re.search(r"\d", str(value))
    return int(match.group(0)) if match else None


def read_workbook(path: Path | str) -> List[_Row]:
    """Read strategy rows from the workbook without touching the database."""
    path = Path(path)
    try:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=False)
    except (OSError, openpyxl.utils.exceptions.InvalidFileException) as exc:
        raise ProfileImportError(f"cannot read workbook {path}: {exc}") from exc
    try:
        worksheet = _find_worksheet(workbook)
        header_row, headers = _find_header_row(worksheet)
        rows: List[_Row] = []
        for row_index in range(header_row + 1, worksheet.max_row + 1):
            catalog = worksheet.cell(row_index, headers["catalog"]).value
            display = worksheet.cell(
                row_index, headers.get("display_name", headers["catalog"])
            ).value
            if not isinstance(catalog, str) or not catalog.strip():
                continue
            if catalog.strip().startswith("="):
                continue
            if _norm(catalog).startswith("SUMA"):
                continue
            values = {
                name: worksheet.cell(row_index, column).value
                for name, column in headers.items()
            }
            rows.append(
                _Row(
                    catalog=catalog.strip(),
                    display_name=str(display).strip() if display else "",
                    values=values,
                )
            )
        if not rows:
            raise ProfileImportError(f"no strategy rows found in {path}")
        return rows
    finally:
        workbook.close()


def parse_nb_ratio(value: object, filters: object = "") -> Optional[Tuple[float, float, str]]:
    """Parse the workbook's Ha:SII proportion, including formulas/HOO.

    Returns ``(ha_ratio, sii_ratio, display_text)`` where the ratios sum to 1.
    """
    filter_text = str(filters or "").upper()
    if "TYLKO HA" in filter_text or "HOO" in filter_text:
        return 1.0, 0.0, "1:0 (HOO)"
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("="):
        quoted = re.findall(r'"([^"]+)"', text)
        text = quoted[-1] if quoted else text
    if "HOO" in text.upper():
        return 1.0, 0.0, "1:0 (HOO)"

    match = re.search(r"(\d+(?:[.,]\d+)?)\s*:\s*(\d+(?:[.,]\d+)?)", text)
    if match:
        ha = float(match.group(1).replace(",", "."))
        sii = float(match.group(2).replace(",", "."))
        total = ha + sii
        if total <= 0:
            return None
        return ha / total, sii / total, f"{ha:g}:{sii:g}"

    match = re.search(r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)", text)
    if match:
        ha = float(match.group(1).replace(",", "."))
        sii = float(match.group(2).replace(",", "."))
        total = ha + sii
        if total <= 0:
            return None
        if total > 1.5:
            return ha / total, sii / total, f"{ha:g}:{sii:g}"
        return ha / total, sii / total, f"{ha:g}:{sii:g}"
    return None


def _profile_from_row(row: _Row, object_name: str, source_file: str) -> ImagingProfile:
    values = row.values
    filters = str(values.get("nb_filters") or "").strip()
    nb_hours = _to_float(values.get("nb_integration_hours"))
    rgb_minutes = _to_int(values.get("rgb_phase_minutes"))
    ratio = parse_nb_ratio(values.get("nb_proportion"), filters)
    ha_hours = _to_float(values.get("nb_ha_oiii_hours"))
    sii_hours = _to_float(values.get("nb_sii_oiii_hours"))
    if nb_hours is not None:
        if ratio is not None:
            if ha_hours is None:
                ha_hours = round(nb_hours * ratio[0], 2)
            if sii_hours is None:
                sii_hours = round(nb_hours * ratio[1], 2)
        elif ha_hours is None and sii_hours is None:
            ha_hours = round(nb_hours / 2.0, 2)
            sii_hours = round(nb_hours / 2.0, 2)

    total_hours = _to_float(values.get("total_hours"))
    if total_hours is None and nb_hours is not None:
        total_hours = round(nb_hours + (rgb_minutes or 0) / 60.0, 2)

    proportion_text = ratio[2] if ratio else str(values.get("nb_proportion") or "").strip()
    ha_share = (
        f"{ratio[0]:.0%}"
        if ratio
        else str(values.get("ha_share") or "").strip()
    )
    return ImagingProfile(
        object_name=object_name,
        catalog=row.catalog,
        display_name=row.display_name,
        rating=_to_rating(values.get("rating")),
        nb_filters=filters,
        nb_proportion=proportion_text,
        ha_share=ha_share,
        hdr_notes=str(values.get("hdr_notes") or "").strip(),
        nb_frame_seconds=_to_int(values.get("nb_frame_seconds")),
        nb_integration_hours=nb_hours,
        nb_ha_oiii_hours=ha_hours,
        nb_sii_oiii_hours=sii_hours,
        rgb_frame_seconds=_to_int(values.get("rgb_frame_seconds")),
        rgb_phase_minutes=rgb_minutes,
        total_hours=total_hours,
        rationale=str(values.get("rationale") or "").strip(),
        session_notes=str(values.get("session_notes") or "").strip(),
        source_file=source_file,
        imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def match_rows(
    rows: Sequence[_Row],
    by_designation: Dict[str, set[str]],
    by_nickname: Dict[str, set[str]],
    primary: Dict[str, set[str]],
    source_file: str,
) -> Tuple[List[ImagingProfile], ImportSummary]:
    """Match parsed rows to catalogue objects and build profiles."""
    profiles: Dict[str, ImagingProfile] = {}
    unmatched: List[str] = []
    matched_rows = 0
    ambiguous = 0

    for row in rows:
        names: set[str] = set()
        for key in split_designations(row.catalog):
            candidates = by_designation.get(key, set())
            preferred = primary.get(key, set()) & candidates
            if preferred:
                candidates = preferred
            elif len(candidates) > 1:
                ambiguous += 1
                logger.warning("Ambiguous designation %r: %s", key, candidates)
            names.update(candidates)

        if not names:
            nick = nickname_key(row.display_name)
            if nick:
                candidates = by_nickname.get(nick, set())
                if len(candidates) > 1:
                    ambiguous += 1
                names.update(candidates)

        if not names:
            unmatched.append(row.catalog)
            continue

        matched_rows += 1
        for object_name in sorted(names):
            profile = _profile_from_row(row, object_name, source_file)
            existing = profiles.get(object_name)
            if existing is None:
                profiles[object_name] = profile
            elif _profile_weight(profile) >= _profile_weight(existing):
                _fill_missing(profile, existing)
                profiles[object_name] = profile
            else:
                _fill_missing(existing, profile)

    summary = ImportSummary(
        imported=len(profiles),
        matched_rows=matched_rows,
        unmatched_rows=len(rows) - matched_rows,
        ambiguous=ambiguous,
        source_file=source_file,
        unmatched=tuple(unmatched),
    )
    return list(profiles.values()), summary


def _profile_weight(profile: ImagingProfile) -> float:
    return profile.total_hours or profile.nb_integration_hours or 0.0


def _fill_missing(target: ImagingProfile, source: ImagingProfile) -> None:
    """Keep descriptive fields from another row for the same object."""
    for field in ("hdr_notes", "nb_proportion", "ha_share", "rationale", "session_notes"):
        if not getattr(target, field) and getattr(source, field):
            setattr(target, field, getattr(source, field))


def import_profiles(
    workbook_path: Path | str,
    db_path: Path | str,
    repository: Optional[PlanningRepository] = None,
) -> ImportSummary:
    """Parse, match and store profiles; leave existing profiles on failure."""
    path = Path(workbook_path)
    rows = read_workbook(path)
    by_designation, by_nickname, primary = load_lookup(db_path)
    profiles, summary = match_rows(
        rows, by_designation, by_nickname, primary, source_file=path.name
    )
    repository = repository or PlanningRepository(db_path)
    repository.replace_profiles(profiles)
    logger.info(
        "Imported %d profiles from %s (%d rows matched, %d unmatched, %d ambiguous)",
        summary.imported,
        path.name,
        summary.matched_rows,
        summary.unmatched_rows,
        summary.ambiguous,
    )
    return summary


def default_phase_budgets(
    profile: ImagingProfile,
    nb_frame_default: int = 180,
    rgb_frame_default: int = 30,
) -> Dict[str, PhaseBudget]:
    """Suggested project budgets for a target, derived from its profile."""
    nb_frame = profile.nb_frame_seconds or nb_frame_default
    rgb_frame = profile.rgb_frame_seconds or rgb_frame_default
    budgets: Dict[str, PhaseBudget] = {}

    ha_hours = profile.nb_ha_oiii_hours
    sii_hours = profile.nb_sii_oiii_hours
    ratio = parse_nb_ratio(profile.nb_proportion, profile.nb_filters)
    if ha_hours is None and sii_hours is None and profile.nb_integration_hours:
        if ratio is not None:
            ha_hours = profile.nb_integration_hours * ratio[0]
            sii_hours = profile.nb_integration_hours * ratio[1]
        else:
            ha_hours = profile.nb_integration_hours / 2.0
            sii_hours = profile.nb_integration_hours / 2.0
    elif ha_hours is None and sii_hours is not None:
        ha_hours = 0.0
    elif sii_hours is None and ha_hours is not None:
        sii_hours = 0.0

    if ha_hours:
        budgets["NB Ha/OIII"] = PhaseBudget(
            "NB Ha/OIII", ha_hours * 60.0, nb_frame
        )
    if sii_hours:
        budgets["NB SII/OIII"] = PhaseBudget(
            "NB SII/OIII", sii_hours * 60.0, nb_frame
        )
    if profile.rgb_phase_minutes:
        budgets["UV/IR"] = PhaseBudget(
            "UV/IR", float(profile.rgb_phase_minutes), rgb_frame
        )
    return budgets
