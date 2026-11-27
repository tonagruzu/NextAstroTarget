"""Rule-based imaging-strategy derivation.

This is a deterministic, explainable starting point for objects without a
curated workbook profile. It uses the local catalogue (including surface
brightness when present) and the configured equipment/sky assumptions. It does
not call an LLM and does not require the network.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional

from src.planning.catalogue import CatalogueObject
from src.planning.imaging_settings import ImagingSettings
from src.planning.models import ImagingProfile

ALGORITHM_VERSION = "1.0"

FAMILY_EMISSION = "emission"
FAMILY_SNR = "snr"
FAMILY_PLANETARY = "planetary"
FAMILY_REFLECTION = "reflection"
FAMILY_DARK = "dark"
FAMILY_OPEN = "open_cluster"
FAMILY_GLOBULAR = "globular"
FAMILY_GALAXY = "galaxy"
FAMILY_UNKNOWN = "unknown"

NB_FAMILIES = {FAMILY_EMISSION, FAMILY_SNR, FAMILY_PLANETARY, FAMILY_DARK, FAMILY_UNKNOWN}
BROADBAND_FAMILIES = {
    FAMILY_REFLECTION,
    FAMILY_OPEN,
    FAMILY_GLOBULAR,
    FAMILY_GALAXY,
}

HDR_SIGNALS = (
    "m42",
    "m 42",
    "orion nebula",
    "m8",
    "m 8",
    "lagoon",
    "m17",
    "m 17",
    "omega nebula",
    "ngc 2024",
    "flame nebula",
    "alnitak",
    "trapezium",
)


def classify(obj: CatalogueObject) -> str:
    text = obj.text()
    if any(
        token in text
        for token in (
            "galaxy",
            "galaxies",
            "gal",
            "gxy",
            "spiral",
            "elliptical",
            "lenticular",
            "seyfert",
            "quasar",
            "galaxy group",
            "galaxy pair",
            "group of galaxies",
        )
    ):
        return FAMILY_GALAXY
    if "supernova remnant" in text or "snr" in text:
        return FAMILY_SNR
    if "planetary" in text or obj.subtype.strip().lower() == "pn":
        return FAMILY_PLANETARY
    if "globular" in text:
        return FAMILY_GLOBULAR
    if "open cluster" in text or obj.subtype.strip().lower() in {"oc", "opn"}:
        return FAMILY_OPEN
    if "reflection" in text:
        return FAMILY_REFLECTION
    if "dark" in text:
        return FAMILY_DARK
    if any(token in text for token in ("emission", "hii", "h ii", "wolf", "bubble")):
        return FAMILY_EMISSION
    return FAMILY_UNKNOWN


def surface_brightness(obj: CatalogueObject) -> Optional[float]:
    if obj.surface_brightness is not None:
        return obj.surface_brightness
    if obj.magnitude is not None and obj.size_arcmin and obj.size_arcmin > 0:
        area_arcsec2 = (obj.size_arcmin * 60.0) ** 2
        return obj.magnitude + 2.5 * math.log10(area_arcsec2)
    return None


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _rating_factor(rating: int) -> float:
    return {5: 1.4, 4: 1.15, 3: 1.0, 2: 0.8, 1: 0.6}.get(rating, 1.0)


def _size_factor(size_arcmin: Optional[float]) -> float:
    if not size_arcmin or size_arcmin <= 0:
        return 1.0
    return _clamp((size_arcmin / 30.0) ** 0.2, 0.8, 1.5)


def _brightness_factor(sb: Optional[float], family: str) -> float:
    if sb is None:
        sb = {
            FAMILY_GALAXY: 22.0,
            FAMILY_EMISSION: 21.0,
            FAMILY_SNR: 22.0,
            FAMILY_PLANETARY: 19.0,
            FAMILY_REFLECTION: 22.0,
            FAMILY_DARK: 23.0,
            FAMILY_OPEN: 20.0,
            FAMILY_GLOBULAR: 20.0,
        }.get(family, 21.0)
    return _clamp((sb - 15.0) / 5.0, 0.4, 2.2)


def _nb_frame_seconds(settings: ImagingSettings) -> int:
    by_bortle = {1: 300, 2: 300, 3: 300, 4: 240, 5: 240, 6: 180, 7: 150, 8: 120, 9: 120}
    base = by_bortle.get(settings.bortle, 180)
    scaled = base * (settings.focal_ratio / 5.6) ** 2
    return int(_clamp(round(scaled / 10.0) * 10, 120, 600))


def _rgb_frame_seconds(family: str, settings: ImagingSettings) -> int:
    if family in {FAMILY_EMISSION, FAMILY_PLANETARY}:
        base = 15 if settings.bortle <= 6 else 30
    elif family in {FAMILY_OPEN, FAMILY_GLOBULAR}:
        base = 15
    elif family == FAMILY_GALAXY:
        base = 30 if settings.bortle >= 7 else 60
    else:
        base = 30
    return int(base)


def _filter_plan(family: str):
    if family in {FAMILY_GALAXY, FAMILY_REFLECTION, FAMILY_OPEN, FAMILY_GLOBULAR}:
        return "UV/IR only (RGB)", 0.0, 0.0
    if family == FAMILY_SNR:
        return "Both narrowband filters (SHO / ForaxX)", 0.55, 0.45
    if family == FAMILY_PLANETARY:
        return "Both narrowband filters (SHO / ForaxX)", 0.55, 0.45
    if family == FAMILY_DARK:
        return "Ha/OIII + SII/OIII (emission background)", 0.5, 0.5
    if family == FAMILY_EMISSION:
        return "Ha/OIII + SII/OIII (SHO / ForaxX)", 0.65, 0.35
    return "Ha/OIII + UV/IR fallback", 0.65, 0.0


def _base_hours(family: str) -> float:
    return {
        FAMILY_EMISSION: 5.0,
        FAMILY_SNR: 7.0,
        FAMILY_PLANETARY: 4.0,
        FAMILY_DARK: 4.0,
        FAMILY_UNKNOWN: 4.0,
    }.get(family, 0.0)


def _rgb_minutes(family: str, brightness: float, size: float, rating: float) -> int:
    base = {
        FAMILY_GALAXY: 60.0,
        FAMILY_REFLECTION: 30.0,
        FAMILY_DARK: 30.0,
        FAMILY_OPEN: 20.0,
        FAMILY_GLOBULAR: 20.0,
        FAMILY_EMISSION: 30.0,
        FAMILY_SNR: 30.0,
        FAMILY_PLANETARY: 20.0,
        FAMILY_UNKNOWN: 30.0,
    }.get(family, 30.0)
    minutes = base * brightness * size * rating
    return int(_clamp(round(minutes / 5.0) * 5, 20, 120))


def _hdr_note(obj: CatalogueObject) -> str:
    haystack = f"{obj.name} {obj.notes}".lower()
    compact = re.sub(r"[^a-z0-9]", "", haystack)
    if any(
        signal in compact
        for signal in (
            "m42",
            "m042",
            "m8",
            "m008",
            "m17",
            "m017",
            "ngc2024",
            "alnitak",
            "trapezium",
        )
    ):
        return "Required: short HDR frames for the bright core in addition to the main plan"
    if "hdr" in haystack:
        return "HDR suggested by the catalogue notes"
    return ""


def _confidence(obj: CatalogueObject, family: str, sb: Optional[float]) -> float:
    if family == FAMILY_UNKNOWN:
        return 0.35
    if obj.surface_brightness is not None and obj.size_arcmin and obj.rating:
        return 0.85
    if sb is not None and obj.rating:
        return 0.7
    return 0.5


def derive_strategy(obj: CatalogueObject, settings: ImagingSettings) -> ImagingProfile:
    """Derive one target's starting strategy."""
    family = classify(obj)
    sb = surface_brightness(obj)
    brightness = _brightness_factor(sb, family)
    size = _size_factor(obj.size_arcmin)
    rating = _rating_factor(obj.rating)
    filters, ha_share, sii_share = _filter_plan(family)

    nb_hours = 0.0
    ha_hours = None
    sii_hours = None
    nb_frame = _nb_frame_seconds(settings)
    if family in NB_FAMILIES:
        nb_hours = _clamp(
            _base_hours(family) * brightness * size * rating, 2.0, 20.0
        )
        nb_hours = round(nb_hours * 2) / 2
        if ha_share:
            ha_hours = round(nb_hours * ha_share * 2) / 2
        if sii_share:
            sii_hours = round(nb_hours * sii_share * 2) / 2

    rgb_frame = _rgb_frame_seconds(family, settings)
    rgb_minutes = _rgb_minutes(family, brightness, size, rating)
    hdr = _hdr_note(obj)
    confidence = _confidence(obj, family, sb)

    nb_text = (
        f"{nb_hours:g} h narrowband"
        if nb_hours
        else "no narrowband phases (broadband only)"
    )
    split_text = (
        f"Ha {ha_hours or 0:g} h / SII {sii_hours or 0:g} h"
        if ha_hours is not None or sii_hours is not None
        else "no Ha/SII split"
    )
    explanation = (
        f"{obj.name}: family {family}; "
        f"surface brightness {sb:.1f} mag/arcsec² "
        if sb is not None
        else f"{obj.name}: family {family}; surface brightness unavailable; "
    ) + (
        f"size {obj.size_arcmin or 'unknown'}′; rating {obj.rating}; "
        f"Bortle {settings.bortle} at f/{settings.focal_ratio:g}. "
        f"Plan: {nb_text} ({split_text}), RGB {rgb_minutes} min at {rgb_frame}s. "
        f"Confidence {confidence:.2f}."
    )

    inputs = {
        "object": asdict(obj),
        "settings": asdict(settings),
        "family": family,
        "surface_brightness": sb,
        "algorithm": ALGORITHM_VERSION,
    }
    return ImagingProfile(
        object_name=obj.name,
        catalog=obj.name,
        display_name=obj.name,
        rating=obj.rating or None,
        nb_filters=filters,
        nb_proportion=f"{ha_share:.0%}/{sii_share:.0%}" if nb_hours else "",
        ha_share=f"{ha_share:.0%}" if nb_hours else "",
        hdr_notes=hdr,
        nb_frame_seconds=nb_frame if nb_hours else None,
        nb_integration_hours=nb_hours if nb_hours else None,
        nb_ha_oiii_hours=ha_hours,
        nb_sii_oiii_hours=sii_hours,
        rgb_frame_seconds=rgb_frame,
        rgb_phase_minutes=rgb_minutes,
        total_hours=round(nb_hours + rgb_minutes / 60.0, 2),
        rationale=explanation,
        session_notes=obj.notes,
        source_file="derived",
        imported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        origin="derived",
        confidence=confidence,
        explanation=explanation,
        algorithm_version=ALGORITHM_VERSION,
        inputs_json=json.dumps(inputs, default=str),
        derived_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def derive_all(
    objects: Iterable[CatalogueObject], settings: ImagingSettings
) -> List[ImagingProfile]:
    return [derive_strategy(obj, settings) for obj in objects]


def _angular_separation_deg(first: CatalogueObject, second: CatalogueObject) -> float:
    if None in (first.ra_deg, first.dec_deg, second.ra_deg, second.dec_deg):
        return 999.0
    ra1 = math.radians(first.ra_deg)
    dec1 = math.radians(first.dec_deg)
    ra2 = math.radians(second.ra_deg)
    dec2 = math.radians(second.dec_deg)
    cos_sep = (
        math.sin(dec1) * math.sin(dec2)
        + math.cos(dec1) * math.cos(dec2) * math.cos(ra1 - ra2)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_sep))))


def find_region_components(
    target: CatalogueObject,
    catalogue: Dict[str, CatalogueObject],
    workbook_profiles: Dict[str, ImagingProfile],
) -> List[tuple[str, ImagingProfile, float]]:
    """Workbook-profiled components inside a large object's apparent radius."""
    if target.size_arcmin is None or target.ra_deg is None or target.dec_deg is None:
        return []
    radius_deg = max(30.0, target.size_arcmin) * 0.75 / 60.0
    family = classify(target)
    components = []
    for name, profile in workbook_profiles.items():
        if name == target.name or profile is None:
            continue
        other = catalogue.get(name)
        if other is None or classify(other) != family:
            continue
        separation = _angular_separation_deg(target, other)
        if separation <= radius_deg:
            components.append((name, profile, separation))
    components.sort(key=lambda item: (item[2], item[0]))
    return components


def find_region_profile(
    target: CatalogueObject,
    catalogue: Dict[str, CatalogueObject],
    workbook_profiles: Dict[str, ImagingProfile],
) -> Optional[ImagingProfile]:
    """Use a curated profile from a component of a large region.

    A large object such as the Cygnus Loop has no workbook row, but its
    components (NGC 6960/6992/6995) do. Pick the nearest same-family component
    with a workbook profile and reuse its strategy, clearly marked as regional.
    """
    components = find_region_components(target, catalogue, workbook_profiles)
    if not components:
        return None

    component_name, profile, separation = components[0]
    explanation = (
        f"{target.name}: no workbook row; regional profile copied from "
        f"{component_name} ({separation:.1f}° away, same object family). "
        f"Consider planning the component(s) separately if they fit the field of view."
    )
    return replace(
        profile,
        object_name=target.name,
        origin="region",
        source_file=f"region:{component_name}",
        explanation=explanation,
        confidence=min(profile.confidence or 0.8, 0.75),
        rationale=(explanation + " " + (profile.rationale or "")).strip(),
        derived_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
