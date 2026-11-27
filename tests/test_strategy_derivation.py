"""Tests for derived imaging strategies."""

from __future__ import annotations

from src.planning.catalogue import CatalogueObject
from src.planning.imaging_settings import ImagingSettings
from src.planning.strategy_derivation import (
    FAMILY_EMISSION,
    FAMILY_GALAXY,
    FAMILY_UNKNOWN,
    classify,
    derive_strategy,
)


def make_object(name="NGC 7000", **overrides):
    values = dict(
        name=name,
        object_type="Neb",
        subtype="HII",
        classification="SHN/h",
        size_arcmin=120.0,
        magnitude=4.0,
        surface_brightness=21.0,
        rating=5,
    )
    values.update(overrides)
    return CatalogueObject(**values)


def test_classification_families():
    assert classify(make_object(object_type="Gal", subtype="Sb")) == FAMILY_GALAXY
    assert classify(make_object(object_type="Neb", subtype="SNR")) != FAMILY_GALAXY
    assert classify(make_object(object_type="Neb", subtype="PN", classification="")) != FAMILY_GALAXY
    assert classify(make_object(object_type="Cl", subtype="OC")) != FAMILY_EMISSION
    assert classify(make_object(object_type="", subtype="")) == FAMILY_UNKNOWN


def test_galaxy_fallback_is_broadband_only():
    galaxy = make_object(
        object_type="Gal",
        subtype="Sb",
        classification="",
        size_arcmin=6.0,
        magnitude=8.4,
        surface_brightness=21.8,
        rating=4,
    )
    profile = derive_strategy(galaxy, ImagingSettings())
    assert profile.origin == "derived"
    assert "UV/IR" in profile.nb_filters
    assert profile.nb_integration_hours is None
    assert profile.nb_ha_oiii_hours is None
    assert profile.nb_sii_oiii_hours is None
    assert profile.rgb_phase_minutes >= 20
    assert profile.rgb_frame_seconds > 0
    assert profile.total_hours == round(profile.rgb_phase_minutes / 60.0, 2)


def test_emission_nebula_has_balance_and_rgb():
    profile = derive_strategy(make_object(), ImagingSettings())
    assert profile.nb_integration_hours and profile.nb_integration_hours >= 2
    assert profile.nb_ha_oiii_hours
    assert profile.nb_sii_oiii_hours
    assert profile.nb_ha_oiii_hours > profile.nb_sii_oiii_hours
    assert profile.rgb_phase_minutes >= 20
    assert "65" in profile.nb_proportion or "64" in profile.nb_proportion


def test_brighter_surface_brightness_gets_less_budget():
    bright = make_object(surface_brightness=18.0, name="Bright")
    faint = make_object(surface_brightness=23.0, name="Faint")
    settings = ImagingSettings()
    bright_profile = derive_strategy(bright, settings)
    faint_profile = derive_strategy(faint, settings)
    assert bright_profile.nb_integration_hours < faint_profile.nb_integration_hours


def test_bortle_changes_frame_length():
    settings_dark = ImagingSettings(bortle=4)
    settings_light = ImagingSettings(bortle=8)
    dark = derive_strategy(make_object(), settings_dark)
    light = derive_strategy(make_object(), settings_light)
    assert dark.nb_frame_seconds > light.nb_frame_seconds


def test_hdr_note_for_bright_core():
    profile = derive_strategy(
        make_object(name="M 042", object_type="Neb", subtype="HII"),
        ImagingSettings(),
    )
    assert "HDR" in profile.hdr_notes


def test_unknown_type_has_low_confidence():
    profile = derive_strategy(
        make_object(object_type="", subtype="", classification="", surface_brightness=None),
        ImagingSettings(),
    )
    assert profile.confidence <= 0.5
    assert "fallback" in profile.nb_filters.lower()
