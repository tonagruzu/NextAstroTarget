"""Tests for optional catalogue enrichment and its offline fallback."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.planning.catalogue import CatalogueObject
from src.planning.enrichment import (
    CatalogueEnricher,
    EnrichmentCache,
    EnrichmentRecord,
    merge_object,
    parse_hyperleda,
    parse_ned,
    parse_simbad,
)
from src.planning.imaging_settings import ImagingSettings
from src.planning.strategy_derivation import derive_strategy


def tap_payload(columns, rows):
    return json.dumps(
        {
            "metadata": [{"name": name} for name in columns],
            "data": rows,
        }
    )


def simbad_payload():
    return tap_payload(
        [
            "main_id",
            "ra",
            "dec",
            "otype_txt",
            "sp_type",
            "galdim_majaxis",
            "galdim_minaxis",
            "galdim_angle",
            "morph_type",
            "V",
            "B",
        ],
        [
            [
                "NGC  6960",
                311.4083,
                30.7083,
                "SNR",
                None,
                70.0,
                6.0,
                60,
                None,
                7.0,
                8.0,
            ]
        ],
    )


def test_parse_simbad_fills_type_size_and_magnitude():
    record = parse_simbad(simbad_payload(), "NGC 6960")
    assert record is not None
    assert record.source == "SIMBAD"
    assert record.object_type == "Supernova remnant"
    assert record.size_arcmin == 70.0
    assert record.magnitude == 7.0
    assert "NGC  6960" in record.identifiers


def test_parse_ned_reports_galaxy_type_and_redshift():
    payload = tap_payload(
        ["prefname", "ra", "dec", "prefphytype", "z"],
        [["NGC 0891", 33.7, 42.3, "G", 0.00176]],
    )
    record = parse_ned(payload, "NGC 891")
    assert record is not None
    assert record.object_type == "Galaxy"
    assert "z=0.00176" in record.notes


def test_parse_hyperleda_converts_log_diameter_and_axis_ratio():
    payload = """
    <table>
      <tr><td>logD25</td><td>2.13</td></tr>
      <tr><td>logR25</td><td>0.40</td></tr>
      <tr><td>mue</td><td>22.6</td></tr>
      <tr><td>PA</td><td>22</td></tr>
    </table>
    """
    record = parse_hyperleda(payload, "NGC 891")
    assert record is not None
    assert record.size_arcmin == pytest.approx(13.49, abs=0.05)
    assert record.surface_brightness == pytest.approx(22.6)
    assert record.inclination == pytest.approx(66.4, abs=0.5)


def test_merge_only_fills_missing_local_values():
    obj = CatalogueObject(
        name="NGC 6960",
        object_type="Nebula",
        size_arcmin=None,
        magnitude=None,
        surface_brightness=21.0,
    )
    record = EnrichmentRecord(
        name="NGC 6960",
        source="SIMBAD",
        object_type="Supernova remnant",
        size_arcmin=70.0,
        magnitude=7.0,
        surface_brightness=19.0,
    )
    merged = merge_object(obj, record)
    assert merged.object_type == "Nebula"  # local value wins
    assert merged.size_arcmin == 70.0
    assert merged.magnitude == 7.0
    assert merged.surface_brightness == 21.0  # local value wins


def test_cache_is_reused_without_another_request(tmp_path):
    calls = []

    def fetcher(url):
        calls.append(url)
        if "sim-tap" in url:
            return simbad_payload()
        raise AssertionError(f"Unexpected URL {url}")

    cache_path = tmp_path / "cache.json"
    obj = CatalogueObject(name="NGC 6960")
    first = CatalogueEnricher(cache_path, fetcher=fetcher)
    enriched, record = first.enrich(obj)
    assert record is not None
    assert record.source == "SIMBAD"
    assert enriched.size_arcmin == 70.0
    assert len(calls) == 1

    def failing_fetcher(url):
        raise AssertionError("cache should have been used")

    second = CatalogueEnricher(cache_path, fetcher=failing_fetcher)
    cached, cached_record = second.enrich(obj)
    assert cached_record is not None
    assert cached.size_arcmin == 70.0


def test_failed_request_falls_back_to_local_and_still_derives(tmp_path, caplog):
    def fetcher(url):
        raise OSError("network down")

    obj = CatalogueObject(
        name="NGC 6960",
        object_type="Nebula",
        subtype="SNR",
        size_arcmin=70.0,
        magnitude=7.0,
        rating=5,
    )
    enricher = CatalogueEnricher(tmp_path / "cache.json", fetcher=fetcher)
    with caplog.at_level("WARNING"):
        merged, record = enricher.enrich(obj)
    assert merged is obj
    assert record is None
    assert any("lookup failed" in message.lower() for message in caplog.messages)

    profile = derive_strategy(merged, ImagingSettings())
    assert profile.nb_integration_hours is not None
    assert "supernova" in profile.nb_filters.lower() or profile.nb_filters


def test_expired_cache_entry_is_ignored(tmp_path):
    path = tmp_path / "cache.json"
    cache = EnrichmentCache(path, ttl_days=1)
    cache.put(
        EnrichmentRecord(
            name="NGC 6960",
            source="SIMBAD",
            fetched_at="2000-01-01T00:00:00+00:00",
        )
    )
    assert cache.get("NGC 6960") is None
