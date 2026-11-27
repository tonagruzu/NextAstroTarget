"""Obstruction-aware night and visibility windows.

All datetimes are naive UTC, matching ``AstronomicalCalculator``. Local-time
conversion happens at the UI edge using the observatory's GMT offset.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from datetime import date as date_type
from datetime import datetime, time, timedelta
from functools import lru_cache
from typing import List, Optional, Sequence, Tuple

from src.horizon.horizon_profile import HorizonProfile
from src.utils.astronomical_calculations import AstronomicalCalculator

DEFAULT_TWILIGHT = -18.0
DEFAULT_SAMPLE_MINUTES = 5
DEFAULT_MIN_INTERVAL_MINUTES = 5.0
MIN_SAMPLE_SECONDS = 60.0


@dataclass(frozen=True)
class NightWindow:
    """The astronomical dark window for one night, in UTC."""

    start: datetime
    end: datetime

    @property
    def duration_hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0


@dataclass(frozen=True)
class VisibilityInterval:
    """A contiguous period in which a target is visible."""

    start: datetime
    end: datetime
    peak_altitude: float
    peak_time: datetime

    @property
    def duration_hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0

    @property
    def midpoint(self) -> datetime:
        return self.start + (self.end - self.start) / 2


@dataclass(frozen=True)
class TargetVisibility:
    """Visibility intervals for one target on one night."""

    ra_deg: float
    dec_deg: float
    intervals: Tuple[VisibilityInterval, ...]
    optimal_index: Optional[int] = None

    @property
    def optimal(self) -> Optional[VisibilityInterval]:
        if self.optimal_index is None:
            return None
        return self.intervals[self.optimal_index]

    @property
    def total_hours(self) -> float:
        return sum(interval.duration_hours for interval in self.intervals)


def _sun_altitude(
    calculator: AstronomicalCalculator,
    moment: datetime,
    latitude: float,
    longitude: float,
) -> float:
    altitude, _ = calculator.calculate_sun_position(moment, latitude, longitude)
    return altitude


def _bisect_crossing(
    function,
    low: datetime,
    high: datetime,
    tolerance_seconds: float = MIN_SAMPLE_SECONDS,
) -> datetime:
    """Find a sign-change time of ``function`` between ``low`` and ``high``."""
    f_low = function(low)
    f_high = function(high)
    if f_low == 0:
        return low
    if f_high == 0:
        return high
    if (f_low > 0) == (f_high > 0):
        return high if abs(f_high) < abs(f_low) else low

    while (high - low).total_seconds() > tolerance_seconds:
        middle = low + (high - low) / 2
        f_middle = function(middle)
        if (f_middle > 0) == (f_low > 0):
            low, f_low = middle, f_middle
        else:
            high, f_high = middle, f_middle
    return low + (high - low) / 2


def night_window(
    night_date: date_type,
    latitude: float,
    longitude: float,
    twilight_altitude: float = DEFAULT_TWILIGHT,
    tz_offset_hours: float = 0.0,
    calculator: Optional[AstronomicalCalculator] = None,
) -> Optional[NightWindow]:
    """Return the dark window that starts on ``night_date`` (local time).

    ``night_date`` is a local calendar date; ``tz_offset_hours`` converts local
    time to UTC. ``None`` is returned when the sun never reaches the requested
    twilight altitude that night (for example an astronomical-darkness-free
    summer night at high latitude).
    """
    calc = calculator or AstronomicalCalculator()
    local_noon = datetime.combine(night_date, time(12, 0))
    start_utc = local_noon - timedelta(hours=tz_offset_hours)
    end_utc = start_utc + timedelta(hours=24)

    def above(moment: datetime) -> float:
        return _sun_altitude(calc, moment, latitude, longitude) - twilight_altitude

    step = timedelta(minutes=10)
    samples: List[datetime] = []
    moment = start_utc
    while moment < end_utc:
        samples.append(moment)
        moment += step
    samples.append(end_utc)

    downward: Optional[datetime] = None
    upward: Optional[datetime] = None
    previous_time = samples[0]
    previous_value = above(previous_time)
    for current_time in samples[1:]:
        current_value = above(current_time)
        if previous_value >= 0 > current_value and downward is None:
            downward = _bisect_crossing(above, previous_time, current_time)
        elif previous_value < 0 <= current_value and downward is not None:
            upward = _bisect_crossing(above, previous_time, current_time)
            break
        previous_time, previous_value = current_time, current_value

    if downward is None:
        if above(start_utc) < 0:
            downward = start_utc
        else:
            return None

    if upward is None:
        if above(end_utc) < 0:
            upward = end_utc
        else:
            return None

    if upward <= downward:
        upward += timedelta(hours=24)
    return NightWindow(downward, upward)


def _interpolate_peak(
    calculator: AstronomicalCalculator,
    ra_hours: float,
    dec: float,
    latitude: float,
    longitude: float,
    start: datetime,
    end: datetime,
    coarse_peak: datetime,
) -> Tuple[float, datetime]:
    """Refine the peak altitude around a coarse peak with 1-minute samples."""
    begin = max(start, coarse_peak - timedelta(minutes=10))
    finish = min(end, coarse_peak + timedelta(minutes=10))
    best_time = coarse_peak
    best_altitude = -90.0
    moment = begin
    while moment <= finish:
        altitude, _ = calculator.calculate_altitude_azimuth(
            ra_hours, dec, moment, latitude, longitude
        )
        if altitude > best_altitude:
            best_altitude = altitude
            best_time = moment
        moment += timedelta(minutes=1)
    return best_altitude, best_time


def target_visibility(
    ra_deg: float,
    dec_deg: float,
    latitude: float,
    longitude: float,
    horizon: HorizonProfile,
    window: NightWindow,
    min_altitude: float = 30.0,
    sample_minutes: int = DEFAULT_SAMPLE_MINUTES,
    min_interval_minutes: float = DEFAULT_MIN_INTERVAL_MINUTES,
    calculator: Optional[AstronomicalCalculator] = None,
) -> TargetVisibility:
    """Compute visibility intervals for a target inside a night window."""
    calc = calculator or AstronomicalCalculator()
    ra_hours = (ra_deg % 360.0) / 15.0
    step = timedelta(minutes=max(1, sample_minutes))

    def sample(moment: datetime) -> Tuple[bool, float]:
        altitude, azimuth = calc.calculate_altitude_azimuth(
            ra_hours, dec_deg, moment, latitude, longitude
        )
        required = max(horizon.altitude_at(azimuth), min_altitude)
        return altitude >= required, altitude

    def visible_sign(moment: datetime) -> float:
        return 1.0 if sample(moment)[0] else -1.0

    times: List[datetime] = []
    moment = window.start
    while moment < window.end:
        times.append(moment)
        moment += step
    times.append(window.end)

    flags: List[bool] = []
    altitudes: List[float] = []
    for moment in times:
        visible, altitude = sample(moment)
        flags.append(visible)
        altitudes.append(altitude)

    raw: List[Tuple[datetime, datetime]] = []
    index = 0
    while index < len(times):
        if not flags[index]:
            index += 1
            continue
        run_start = index
        while index < len(times) and flags[index]:
            index += 1
        run_end = index - 1

        if run_start == 0:
            start = window.start
        else:
            start = _bisect_crossing(
                visible_sign,
                times[run_start - 1],
                times[run_start],
            )
        if run_end == len(times) - 1:
            end = window.end
        else:
            end = _bisect_crossing(
                visible_sign,
                times[run_end],
                times[run_end + 1],
            )
        raw.append((start, end))

    merged: List[Tuple[datetime, datetime]] = []
    merge_gap = timedelta(minutes=min_interval_minutes)
    for start, end in raw:
        if merged and start - merged[-1][1] < merge_gap:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))

    intervals: List[VisibilityInterval] = []
    for start, end in merged:
        if (end - start).total_seconds() < min_interval_minutes * 60.0:
            continue

        # Coarse peak from the sample grid, then a 1-minute refinement.
        peak_index = None
        peak_value = -90.0
        cursor = bisect.bisect_left(times, start)
        while cursor < len(times) and times[cursor] <= end:
            if altitudes[cursor] > peak_value:
                peak_value = altitudes[cursor]
                peak_index = cursor
            cursor += 1
        coarse_peak = times[peak_index] if peak_index is not None else start
        peak_altitude, peak_time = _interpolate_peak(
            calc, ra_hours, dec_deg, latitude, longitude, start, end, coarse_peak
        )
        intervals.append(
            VisibilityInterval(start, end, peak_altitude, peak_time)
        )

    optimal_index = None
    if intervals:
        optimal_index = max(
            range(len(intervals)), key=lambda i: intervals[i].peak_altitude
        )

    return TargetVisibility(
        ra_deg=ra_deg,
        dec_deg=dec_deg,
        intervals=tuple(intervals),
        optimal_index=optimal_index,
    )


@lru_cache(maxsize=1024)
def cached_target_visibility(
    ra_deg: float,
    dec_deg: float,
    latitude: float,
    longitude: float,
    horizon: HorizonProfile,
    window: NightWindow,
    min_altitude: float = 30.0,
    sample_minutes: int = DEFAULT_SAMPLE_MINUTES,
    min_interval_minutes: float = DEFAULT_MIN_INTERVAL_MINUTES,
) -> TargetVisibility:
    """Cached wrapper around :func:`target_visibility`.

    The cache key includes the target, location, horizon, window and settings,
    so repeated forecasts of the same night reuse the computation.
    """
    return target_visibility(
        ra_deg,
        dec_deg,
        latitude,
        longitude,
        horizon,
        window,
        min_altitude=min_altitude,
        sample_minutes=sample_minutes,
        min_interval_minutes=min_interval_minutes,
    )
