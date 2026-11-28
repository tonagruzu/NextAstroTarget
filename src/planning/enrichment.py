"""Optional read-only catalogue enrichment (SIMBAD, NED, HyperLEDA).

The derivation engine normally works from the local catalogue only. When the
user explicitly enables enrichment, this module fills *missing* fields from
public services and caches the result locally. Nothing is ever written back to
the source catalogues, and any network failure falls back to the local object.

The network is deliberately isolated behind a small ``fetcher`` callable so the
parsers and cache can be tested offline.
"""

from __future__ import annotations

import html
import json
import logging
import math
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from src.planning.catalogue import CatalogueObject

logger = logging.getLogger(__name__)

CACHE_VERSION = 1
CACHE_TTL_DAYS = 180
DEFAULT_TIMEOUT = 8.0
USER_AGENT = "NextAstroTarget/2.3 enrichment (https://github.com/tonagruzu/NextAstroTarget)"

# The Strasbourg CDS host is the canonical one, but it is currently degraded
# (cybersecurity incident). The Harvard and IDIA mirrors serve the same TAP
# schema, so try them in this order.
SIMBAD_MIRRORS = (
    "https://simbad.cfa.harvard.edu/simbad/sim-tap/sync",
    "https://simbad.idia.ac.za/simbad/sim-tap/sync",
    "https://simbad.cds.unistra.fr/simbad/sim-tap/sync",
)
NED_TAP = "https://ned.ipac.caltech.edu/tap/sync"
HYPERLEDA_URL = "https://leda.univ-lyon1.fr/ledacat.cgi?o={name}"

SIMBAD_QUERY = (
    "SELECT TOP 1 b.main_id, b.ra, b.dec, b.otype_txt, b.sp_type, "
    "b.galdim_majaxis, b.galdim_minaxis, b.galdim_angle, b.morph_type, "
    "f.V, f.B "
    "FROM basic AS b "
    "JOIN ident AS i ON b.oid = i.oidref "
    "LEFT JOIN allfluxes AS f ON b.oid = f.oidref "
    "WHERE i.id = '{name}'"
)

GALAXY_TYPES = {
    "G",
    "GPair",
    "GTrpl",
    "GGroup",
    "GClstr",
    "IG",
    "EmG",
    "SBG",
    "AGN",
    "QSO",
    "BLL",
    "Sy1",
    "Sy2",
    "LSB",
    "rG",
    "H2G",
}

TYPE_TEXT = {
    "G": "Galaxy",
    "GPair": "Galaxy pair",
    "GTrpl": "Galaxy trio",
    "GGroup": "Galaxy group",
    "GClstr": "Galaxy cluster",
    "IG": "Galaxy",
    "EmG": "Galaxy",
    "SBG": "Galaxy",
    "AGN": "Galaxy",
    "QSO": "Quasar",
    "BLL": "Blazar",
    "Sy1": "Galaxy",
    "Sy2": "Galaxy",
    "H2G": "Galaxy",
    "rG": "Galaxy",
    "LSB": "Galaxy",
    "HII": "Emission nebula",
    "EmN": "Emission nebula",
    "SNR": "Supernova remnant",
    "PN": "Planetary nebula",
    "RNe": "Reflection nebula",
    "DNe": "Dark nebula",
    "OpC": "Open cluster",
    "GlC": "Globular cluster",
    "Cl*": "Cluster of stars",
    "ISM": "Nebula",
    "Neb": "Nebula",
    "MolCld": "Nebula",
    "HI": "Nebula",
    "Cld": "Nebula",
}


def _as_float(value) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean(value) -> str:
    return str(value or "").strip()


def _normalise_name(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip().casefold()


def _escape_adql(value: str) -> str:
    return value.replace("'", "''")


def http_get(url: str, timeout: float = DEFAULT_TIMEOUT) -> str:
    """Fetch ``url`` as text with a descriptive user agent."""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/plain, */*",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


@dataclass(frozen=True)
class EnrichmentRecord:
    """Fields that an external service can contribute."""

    name: str
    source: str
    object_type: str = ""
    classification: str = ""
    identifiers: Tuple[str, ...] = ()
    size_arcmin: Optional[float] = None
    magnitude: Optional[float] = None
    surface_brightness: Optional[float] = None
    inclination: Optional[float] = None
    notes: str = ""
    fetched_at: str = ""
    raw: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, object]:
        return {
            "name": self.name,
            "source": self.source,
            "object_type": self.object_type,
            "classification": self.classification,
            "identifiers": list(self.identifiers),
            "size_arcmin": self.size_arcmin,
            "magnitude": self.magnitude,
            "surface_brightness": self.surface_brightness,
            "inclination": self.inclination,
            "notes": self.notes,
            "fetched_at": self.fetched_at,
            "raw": self.raw,
            "cache_version": CACHE_VERSION,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "EnrichmentRecord":
        return cls(
            name=_clean(data.get("name")),
            source=_clean(data.get("source")),
            object_type=_clean(data.get("object_type")),
            classification=_clean(data.get("classification")),
            identifiers=tuple(str(item) for item in data.get("identifiers", [])),
            size_arcmin=_as_float(data.get("size_arcmin")),
            magnitude=_as_float(data.get("magnitude")),
            surface_brightness=_as_float(data.get("surface_brightness")),
            inclination=_as_float(data.get("inclination")),
            notes=_clean(data.get("notes")),
            fetched_at=_clean(data.get("fetched_at")),
            raw=dict(data.get("raw") or {}),
        )


def merge_object(
    obj: CatalogueObject, record: EnrichmentRecord
) -> CatalogueObject:
    """Return ``obj`` with missing characteristics filled from ``record``."""
    return replace(
        obj,
        object_type=obj.object_type or record.object_type,
        classification=obj.classification or record.classification,
        size_arcmin=(
            obj.size_arcmin if obj.size_arcmin is not None else record.size_arcmin
        ),
        magnitude=obj.magnitude if obj.magnitude is not None else record.magnitude,
        surface_brightness=(
            obj.surface_brightness
            if obj.surface_brightness is not None
            else record.surface_brightness
        ),
        inclination=(
            obj.inclination if obj.inclination is not None else record.inclination
        ),
        notes=obj.notes or record.notes,
    )


def merge_records(name: str, records: Iterable[EnrichmentRecord]) -> Optional[EnrichmentRecord]:
    """Combine source records, first value winning per field."""
    records = [record for record in records if record is not None]
    if not records:
        return None
    sources: List[str] = []
    identifiers: List[str] = []
    notes: List[str] = []
    raw: Dict[str, object] = {}
    combined = EnrichmentRecord(name=name, source="")
    for record in records:
        if record.source and record.source not in sources:
            sources.append(record.source)
        for identifier in record.identifiers:
            if identifier and identifier not in identifiers:
                identifiers.append(identifier)
        if record.notes and record.notes not in notes:
            notes.append(record.notes)
        if record.source:
            raw[record.source] = record.raw
        combined = EnrichmentRecord(
            name=name,
            source=combined.source,
            object_type=combined.object_type or record.object_type,
            classification=combined.classification or record.classification,
            identifiers=combined.identifiers,
            size_arcmin=(
                combined.size_arcmin
                if combined.size_arcmin is not None
                else record.size_arcmin
            ),
            magnitude=(
                combined.magnitude
                if combined.magnitude is not None
                else record.magnitude
            ),
            surface_brightness=(
                combined.surface_brightness
                if combined.surface_brightness is not None
                else record.surface_brightness
            ),
            inclination=(
                combined.inclination
                if combined.inclination is not None
                else record.inclination
            ),
            notes=combined.notes or record.notes,
            fetched_at=combined.fetched_at or record.fetched_at,
            raw=combined.raw,
        )
    return replace(
        combined,
        source="+".join(sources),
        identifiers=tuple(identifiers),
        notes="; ".join(notes),
        fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        raw=raw,
    )


def _payload_rows(payload: str) -> List[Dict[str, object]]:
    """Decode a TAP JSON response into a list of column dictionaries."""
    data = json.loads(payload)
    columns = [item.get("name") for item in data.get("metadata", [])]
    rows = []
    for row in data.get("data", []) or []:
        rows.append(dict(zip(columns, row)))
    return rows


def parse_simbad(payload: str, name: str) -> Optional[EnrichmentRecord]:
    rows = _payload_rows(payload)
    if not rows:
        return None
    row = rows[0]
    type_code = _clean(row.get("otype_txt"))
    if not type_code or type_code in {"NO", "ERR"}:
        return None
    object_type = TYPE_TEXT.get(type_code, type_code)
    identifiers = tuple(
        item
        for item in (_clean(row.get("main_id")),)
        if item
    )
    notes_parts = []
    if _clean(row.get("sp_type")):
        notes_parts.append(f"SIMBAD spectral type {_clean(row.get('sp_type'))}")
    if _clean(row.get("morph_type")):
        notes_parts.append(f"SIMBAD morphology {_clean(row.get('morph_type'))}")
    return EnrichmentRecord(
        name=name,
        source="SIMBAD",
        object_type=object_type,
        classification=_clean(row.get("morph_type")),
        identifiers=identifiers,
        size_arcmin=_as_float(row.get("galdim_majaxis")),
        magnitude=_as_float(row.get("V")),
        notes="; ".join(notes_parts),
        raw={"otype": type_code, "row": row},
    )


def parse_ned(payload: str, name: str) -> Optional[EnrichmentRecord]:
    rows = _payload_rows(payload)
    if not rows:
        return None
    return parse_ned_row(rows[0], name)


def parse_ned_row(row: Dict[str, object], name: str) -> Optional[EnrichmentRecord]:
    type_code = _clean(row.get("prefphytype"))
    if not type_code:
        return None

    if type_code.startswith("G") or type_code in GALAXY_TYPES:
        object_type = "Galaxy"
    elif type_code.startswith("QSO"):
        object_type = "Quasar"
    else:
        object_type = type_code

    prefname = _clean(row.get("prefname"))
    notes_parts = []
    if prefname:
        notes_parts.append(f"NED name {prefname}")
    redshift = _as_float(row.get("z"))
    if redshift is not None:
        notes_parts.append(f"NED redshift z={redshift:g}")
    return EnrichmentRecord(
        name=name,
        source="NED",
        object_type=object_type,
        classification=type_code,
        identifiers=(prefname,) if prefname else (),
        notes="; ".join(notes_parts),
        raw={"row": row},
    )


def _hyperleda_value(text: str, *keys: str) -> Optional[float]:
    for key in keys:
        match = re.search(
            rf"\b{re.escape(key)}\b\s*(?:[:=]\s*)?([-+]?\d+(?:\.\d+)?)",
            text,
            re.IGNORECASE,
        )
        if match:
            return _as_float(match.group(1))
    return None


def parse_hyperleda(payload: str, name: str) -> Optional[EnrichmentRecord]:
    """Parse the HyperLEDA object page.

    HyperLEDA exposes parameters such as ``logD25`` (log10 of the optical
    diameter in 0.1 arcmin), ``logR25`` (log axis ratio), ``mu0``/``mue``
    (central/effective surface brightness) and ``pa``. The page layout has
    changed over time, so the parser accepts both ``key = value`` and table
    cells and simply leaves absent values unset.
    """
    text = html.unescape(re.sub(r"<[^>]+>", " ", payload))
    text = re.sub(r"\s+", " ", text)

    log_d25 = _hyperleda_value(text, "logD25", "logd25")
    log_r25 = _hyperleda_value(text, "logR25", "logr25")
    mu0 = _hyperleda_value(text, "mu0", "mu_0")
    mue = _hyperleda_value(text, "mue", "mu_e")
    bt = _hyperleda_value(text, "Bt", "bt")
    pa = _hyperleda_value(text, "PA", "pa")

    if all(value is None for value in (log_d25, log_r25, mu0, mue, bt)):
        return None

    size_arcmin = None
    if log_d25 is not None:
        size_arcmin = 10 ** (log_d25 - 1.0)

    inclination = None
    if log_r25 is not None:
        ratio = 10 ** (-abs(log_r25))
        inclination = math.degrees(math.acos(max(-1.0, min(1.0, ratio))))

    notes_parts = ["HyperLEDA"]
    if pa is not None:
        notes_parts.append(f"PA {pa:g}°")
    return EnrichmentRecord(
        name=name,
        source="HyperLEDA",
        classification="Galaxy",
        size_arcmin=size_arcmin,
        magnitude=bt,
        surface_brightness=mue if mue is not None else mu0,
        inclination=inclination,
        notes="; ".join(notes_parts),
        raw={"logD25": log_d25, "logR25": log_r25, "mu0": mu0, "mue": mue},
    )


class EnrichmentCache:
    """Small JSON cache with a timestamp per object."""

    def __init__(self, path: Path | str, ttl_days: int = CACHE_TTL_DAYS):
        self.path = Path(path)
        self.ttl = timedelta(days=ttl_days)
        self._data: Optional[Dict[str, Dict[str, object]]] = None

    def _load(self) -> Dict[str, Dict[str, object]]:
        if self._data is not None:
            return self._data
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        entries = payload.get("entries") if isinstance(payload, dict) else None
        self._data = entries if isinstance(entries, dict) else {}
        return self._data

    def get(self, name: str) -> Optional[EnrichmentRecord]:
        entry = self._load().get(_normalise_name(name))
        if not entry:
            return None
        record = EnrichmentRecord.from_dict(entry)
        try:
            fetched = datetime.fromisoformat(record.fetched_at)
        except ValueError:
            return None
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - fetched > self.ttl:
            return None
        return record

    def put(self, record: EnrichmentRecord) -> None:
        if not record.fetched_at:
            record = replace(
                record,
                fetched_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
        data = self._load()
        data[_normalise_name(record.name)] = record.to_dict()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(
                json.dumps(
                    {"version": CACHE_VERSION, "entries": data},
                    indent=2,
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            temporary.replace(self.path)
        except OSError as exc:
            logger.warning("Could not write enrichment cache %s: %s", self.path, exc)


def _looks_like_galaxy(obj: Optional[CatalogueObject]) -> bool:
    if obj is None:
        return False
    text = f"{obj.object_type} {obj.subtype} {obj.classification}".lower()
    return any(
        token in text
        for token in ("galaxy", "galaxies", "gal", "gxy", "spiral", "elliptical")
    )


class CatalogueEnricher:
    """Look up an object in SIMBAD, NED and HyperLEDA with a local cache."""

    def __init__(
        self,
        cache_path: Path | str,
        timeout: float = DEFAULT_TIMEOUT,
        fetcher: Optional[Callable[[str], str]] = None,
        ttl_days: int = CACHE_TTL_DAYS,
        simbad_mirrors: Iterable[str] = SIMBAD_MIRRORS,
    ):
        self.cache = EnrichmentCache(cache_path, ttl_days=ttl_days)
        self.timeout = timeout
        self.fetcher = fetcher or (lambda url: http_get(url, timeout))
        self.simbad_mirrors = tuple(simbad_mirrors)

    # -- source queries -------------------------------------------------

    def _simbad(self, name: str) -> Optional[EnrichmentRecord]:
        query = SIMBAD_QUERY.format(name=_escape_adql(name))
        params = urllib.parse.urlencode(
            {"request": "doQuery", "lang": "adql", "format": "json", "query": query}
        )
        last_error: Optional[Exception] = None
        for base in self.simbad_mirrors:
            try:
                payload = self.fetcher(f"{base}?{params}")
                record = parse_simbad(payload, name)
                if record is not None:
                    return record
            except Exception as exc:  # network, JSON or schema failure
                last_error = exc
                continue
        if last_error is not None:
            logger.warning("SIMBAD lookup failed for %s: %s", name, last_error)
        return None

    def _ned(self, obj: CatalogueObject) -> Optional[EnrichmentRecord]:
        if obj.ra_deg is None or obj.dec_deg is None:
            return None
        query = (
            "SELECT TOP 25 prefname, ra, dec, prefphytype, z "
            "FROM NEDTAP.objdir "
            "WHERE 1=CONTAINS(POINT('ICRS',ra,dec), "
            f"CIRCLE('ICRS',{obj.ra_deg:.6f},{obj.dec_deg:.6f},0.08)) "
            "AND prefphytype IS NOT NULL"
        )
        params = urllib.parse.urlencode(
            {"REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "json", "QUERY": query}
        )
        try:
            payload = self.fetcher(f"{NED_TAP}?{params}")
        except Exception as exc:
            logger.warning("NED lookup failed for %s: %s", obj.name, exc)
            return None
        try:
            rows = _payload_rows(payload)
        except Exception as exc:
            logger.warning("Could not parse NED response for %s: %s", obj.name, exc)
            return None
        if not rows:
            return None
        # TAP did not accept ORDER BY DISTANCE on this service, so pick the
        # nearest row in Python.
        def separation(row: Dict[str, object]) -> float:
            ra = _as_float(row.get("ra"))
            dec = _as_float(row.get("dec"))
            if ra is None or dec is None:
                return 999.0
            ra1, dec1 = math.radians(obj.ra_deg), math.radians(obj.dec_deg)
            ra2, dec2 = math.radians(ra), math.radians(dec)
            return math.degrees(
                math.acos(
                    max(
                        -1.0,
                        min(
                            1.0,
                            math.sin(dec1) * math.sin(dec2)
                            + math.cos(dec1) * math.cos(dec2) * math.cos(ra1 - ra2),
                        ),
                    )
                )
            )

        rows.sort(key=separation)
        return parse_ned_row(rows[0], obj.name)

    def _hyperleda(self, obj: CatalogueObject) -> Optional[EnrichmentRecord]:
        url = HYPERLEDA_URL.format(name=urllib.parse.quote(obj.name))
        try:
            payload = self.fetcher(url)
        except Exception as exc:
            logger.warning("HyperLEDA lookup failed for %s: %s", obj.name, exc)
            return None
        try:
            return parse_hyperleda(payload, obj.name)
        except Exception as exc:
            logger.warning("Could not parse HyperLEDA response for %s: %s", obj.name, exc)
            return None

    # -- public API -----------------------------------------------------

    def lookup(self, obj: CatalogueObject) -> Optional[EnrichmentRecord]:
        records: List[EnrichmentRecord] = []
        simbad = self._simbad(obj.name)
        if simbad is not None:
            records.append(simbad)
        galaxy = _looks_like_galaxy(obj) or (
            simbad is not None and "galaxy" in simbad.object_type.lower()
        )
        if galaxy:
            ned = self._ned(obj)
            if ned is not None:
                records.append(ned)
            hyperleda = self._hyperleda(obj)
            if hyperleda is not None:
                records.append(hyperleda)
        if not records:
            return None
        record = merge_records(obj.name, records)
        if record is not None:
            self.cache.put(record)
        return record

    def enrich(
        self, obj: CatalogueObject
    ) -> Tuple[CatalogueObject, Optional[EnrichmentRecord]]:
        """Return the object with missing fields filled and the record used."""
        cached = self.cache.get(obj.name)
        record = cached if cached is not None else self.lookup(obj)
        if record is None:
            return obj, None
        return merge_object(obj, record), record
