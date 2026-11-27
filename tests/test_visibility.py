"""Tests for dark-window and target-visibility calculations."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from src.horizon.horizon_profile import HorizonProfile
from src.horizon.visibility import (
    cached_target_visibility,
    night_window,
    target_visibility,
)
from src.utils.astronomical_calculations import AstronomicalCalculator

LAT = 54.38
LON = 18.49
CALC = AstronomicalCalculator()


def test_astronomical_night_window_boundaries():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    assert timedelta(hours=5) < (window.end - window.start) < timedelta(hours=12)
    for moment in (window.start, window.end):
        altitude, _ = CALC.calculate_sun_position(moment, LAT, LON)
        assert altitude == pytest.approx(-18.0, abs=0.05)


def test_nautical_twilight_window_is_longer():
    astronomical = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    nautical = night_window(date(2026, 3, 20), LAT, LON, -12.0, 0.0)
    assert astronomical is not None and nautical is not None
    assert nautical.start < astronomical.start
    assert nautical.end > astronomical.end


def test_no_astronomical_darkness_in_summer():
    assert night_window(date(2026, 6, 21), LAT, LON, -18.0, 0.0) is None


def test_polar_winter_window_is_whole_day():
    window = night_window(date(2026, 12, 21), 85.0, 15.0, -18.0, 0.0)
    assert window is not None
    assert window.duration_hours == pytest.approx(24.0)


def test_timezone_offset_does_not_move_same_evening_event():
    utc = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    local = night_window(date(2026, 3, 20), LAT, LON, -18.0, 1.0)
    assert utc is not None and local is not None
    assert local.start == utc.start
    assert local.end == utc.end


def test_circumpolar_target_is_visible_all_window():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    result = target_visibility(
        ra_deg=37.95,
        dec_deg=89.26,
        latitude=LAT,
        longitude=LON,
        horizon=HorizonProfile.flat(),
        window=window,
        min_altitude=30.0,
    )
    assert len(result.intervals) == 1
    assert result.intervals[0].start == window.start
    assert result.intervals[0].end == window.end
    assert result.intervals[0].peak_altitude > 50.0


def test_target_that_never_rises_has_no_intervals():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    result = target_visibility(
        ra_deg=100.0,
        dec_deg=-80.0,
        latitude=LAT,
        longitude=LON,
        horizon=HorizonProfile.flat(),
        window=window,
        min_altitude=30.0,
    )
    assert result.intervals == ()
    assert result.optimal is None


def test_target_rising_above_eastern_obstruction_starts_later():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    horizon = HorizonProfile.from_points(
        [(0, 0), (45, 0), (90, 60), (135, 0), (180, 0), (270, 0), (359, 0)]
    )
    result = target_visibility(
        ra_deg=180.0,
        dec_deg=0.0,
        latitude=LAT,
        longitude=LON,
        horizon=horizon,
        window=window,
        min_altitude=10.0,
    )
    assert result.intervals
    assert result.intervals[0].start > window.start + timedelta(minutes=5)


def test_southern_obstruction_splits_visibility_in_two():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    horizon = HorizonProfile.from_points(
        [(0, 0), (90, 0), (170, 50), (190, 50), (270, 0), (359, 0)]
    )
    result = target_visibility(
        ra_deg=180.0,
        dec_deg=0.0,
        latitude=LAT,
        longitude=LON,
        horizon=horizon,
        window=window,
        min_altitude=10.0,
    )
    assert len(result.intervals) == 2
    first, second = result.intervals
    assert first.end < second.start
    assert result.optimal_index == max(
        range(2), key=lambda index: result.intervals[index].peak_altitude
    )


def test_duration_and_peak_are_reported():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    result = target_visibility(
        ra_deg=37.95,
        dec_deg=89.26,
        latitude=LAT,
        longitude=LON,
        horizon=HorizonProfile.flat(),
        window=window,
        min_altitude=30.0,
    )
    interval = result.intervals[0]
    assert interval.duration_hours == pytest.approx(window.duration_hours, abs=0.02)
    assert interval.peak_time >= interval.start
    assert result.total_hours == pytest.approx(interval.duration_hours)


def test_cache_reuses_repeated_request():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    cached_target_visibility.cache_clear()
    first = cached_target_visibility(
        37.95, 89.26, LAT, LON, HorizonProfile.flat(), window, 30.0
    )
    second = cached_target_visibility(
        37.95, 89.26, LAT, LON, HorizonProfile.flat(), window, 30.0
    )
    assert first == second
    info = cached_target_visibility.cache_info()
    assert info.misses == 1
    assert info.hits == 1


def test_short_visibility_is_dropped():
    window = night_window(date(2026, 3, 20), LAT, LON, -18.0, 0.0)
    assert window is not None
    # Horizon of 89° leaves almost nothing usable for a normal target.
    horizon = HorizonProfile.from_points([(0, 89), (180, 89), (359, 89)])
    result = target_visibility(
        ra_deg=37.95,
        dec_deg=89.26,
        latitude=LAT,
        longitude=LON,
        horizon=horizon,
        window=window,
        min_altitude=30.0,
    )
    assert result.intervals == ()

def test_azimuth_convention_is_north_eastward():
    moment = datetime(2026, 3, 20, 22, 0)
    lst = CALC.local_sidereal_time(moment, LON)
    altitude, azimuth = CALC.calculate_altitude_azimuth(lst, 0.0, moment, LAT, LON)
    assert altitude > 30.0
    assert abs(azimuth - 180.0) < 0.5
