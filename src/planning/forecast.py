"""Night forecast for a scheduling project.

The project is the persistent plan; a forecast lists each target's actual
window of opportunity for one night, gated by the local obstruction horizon and
the dark window. The stored "slot_minutes" setting is the minimum window a
target must offer to be considered; it is not a fixed exposure slot.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from src.horizon.visibility import (
    NightWindow,
    TargetVisibility,
    cached_target_visibility,
    night_window,
)
from src.planning.models import PHASE_LABELS, ProjectTarget, SchedulingProject
from src.utils.astronomical_calculations import AstronomicalCalculator

MIN_WINDOW_MINUTES = 5.0
FILTER_CYCLE_FRAMES = 10


@dataclass(frozen=True)
class TargetInfo:
    """Catalogue values the forecast needs for a project target."""

    object_name: str
    ra_deg: float
    dec_deg: float
    rating: float = 0.0


@dataclass(frozen=True)
class PhaseAllocation:
    """Time and frames booked for one filter inside a target's window."""

    phase: str
    minutes: float
    frames: int
    frame_seconds: int


@dataclass(frozen=True)
class ForecastSlot:
    """One target's window of opportunity on a night."""

    target_name: str
    start: datetime
    end: datetime
    phase: str
    budget_minutes: float
    altitude: float
    moon_separation: float
    moon_index: float
    ra_deg: float
    dec_deg: float
    rating: float
    allocations: Tuple[PhaseAllocation, ...] = ()
    unallocated_minutes: float = 0.0

    @property
    def minutes(self) -> float:
        return (self.end - self.start).total_seconds() / 60.0

    @property
    def duration_hours(self) -> float:
        return self.minutes / 60.0


@dataclass(frozen=True)
class UnscheduledTarget:
    target_name: str
    reason: str


@dataclass(frozen=True)
class Forecast:
    night_date: date
    window: Optional[NightWindow]
    slots: Tuple[ForecastSlot, ...]
    unscheduled: Tuple[UnscheduledTarget, ...]


@dataclass
class _Candidate:
    target: ProjectTarget
    info: TargetInfo
    visibility: TargetVisibility
    eligible: List[Tuple[datetime, datetime]]
    priority: Tuple


def _overlap_seconds(
    first: Tuple[datetime, datetime], second: Tuple[datetime, datetime]
) -> float:
    start = max(first[0], second[0])
    end = min(first[1], second[1])
    return max(0.0, (end - start).total_seconds())


class _MoonModel:
    def __init__(self, calculator: AstronomicalCalculator):
        self.calc = calculator
        self._phase_cache: Dict[datetime, Dict] = {}

    def index(self, ra_deg: float, dec_deg: float, moment: datetime) -> float:
        phase = self._phase_cache.get(moment)
        if phase is None:
            phase = self.calc.calculate_moon_phase(moment)
            self._phase_cache[moment] = phase
        separation = self.calc.calculate_moon_separation(
            (ra_deg % 360.0) / 15.0, dec_deg, moment
        )
        return self.calc.calculate_moon_index(
            separation, phase.get("illumination", 0.0)
        )

    def separation(self, ra_deg: float, dec_deg: float, moment: datetime) -> float:
        return self.calc.calculate_moon_separation(
            (ra_deg % 360.0) / 15.0, dec_deg, moment
        )


def _eligible_intervals(
    visibility: TargetVisibility,
    ra_deg: float,
    dec_deg: float,
    moon_limit: float,
    moon: _MoonModel,
    sample_minutes: int = 5,
) -> List[Tuple[datetime, datetime]]:
    if moon_limit <= 0:
        return [(interval.start, interval.end) for interval in visibility.intervals]

    eligible: List[Tuple[datetime, datetime]] = []
    step = timedelta(minutes=sample_minutes)
    for interval in visibility.intervals:
        moments = []
        moment = interval.start
        while moment < interval.end:
            moments.append(moment)
            moment += step
        moments.append(interval.end)
        flags = [
            moon.index(ra_deg, dec_deg, moment) >= moon_limit for moment in moments
        ]
        index = 0
        while index < len(moments):
            if not flags[index]:
                index += 1
                continue
            run_start = index
            while index < len(moments) and flags[index]:
                index += 1
            run_end = index - 1
            start = moments[run_start] if run_start > 0 else interval.start
            end = moments[run_end] if run_end < len(moments) - 1 else interval.end
            if (end - start).total_seconds() >= MIN_WINDOW_MINUTES * 60:
                eligible.append((start, end))
    return eligible


def _dominant_phase(target: ProjectTarget) -> Tuple[str, float]:
    if not target.phases:
        return "—", 0.0
    phase = max(target.phases.values(), key=lambda item: item.minutes)
    return phase.phase, phase.minutes


def _allocate_window(
    target: ProjectTarget, window_minutes: float, cycle_frames: int = FILTER_CYCLE_FRAMES
) -> Tuple[List[PhaseAllocation], float]:
    """Distribute a window across filters in 10-frame rotations.

    Each cycle takes up to ``cycle_frames`` from every active filter. A filter
    leaves the rotation when its required frames are collected, freeing the
    remaining time for the others.
    """
    ordered = [
        target.phases[name] for name in PHASE_LABELS if name in target.phases
    ]
    ordered += [
        phase
        for name, phase in target.phases.items()
        if name not in PHASE_LABELS
    ]
    required = {
        phase.phase: max(0, phase.frames())
        for phase in ordered
        if phase.frame_seconds > 0
    }
    working = {name: frames for name, frames in required.items() if frames > 0}
    booked = {name: 0 for name in required}
    remaining_seconds = max(0.0, window_minutes * 60.0)

    while working and remaining_seconds > 0:
        cycle = [
            (name, min(cycle_frames, working[name]))
            for name in ordered_names(working, ordered)
        ]
        cycle_seconds = sum(
            frames * target.phases[name].frame_seconds for name, frames in cycle
        )
        if cycle_seconds <= remaining_seconds:
            for name, frames in cycle:
                booked[name] += frames
                working[name] -= frames
                if working[name] <= 0:
                    working.pop(name, None)
            remaining_seconds -= cycle_seconds
            continue

        # Partial final cycle: take whole frames in rotation order.
        for name, frames in cycle:
            frame_seconds = target.phases[name].frame_seconds
            fit = min(
                frames,
                int(remaining_seconds // frame_seconds),
                working[name],
            )
            if fit > 0:
                booked[name] += fit
                working[name] -= fit
                remaining_seconds -= fit * frame_seconds
            if remaining_seconds < frame_seconds:
                break
        break

    allocations = [
        PhaseAllocation(
            phase=phase.phase,
            minutes=booked[phase.phase] * phase.frame_seconds / 60.0,
            frames=booked[phase.phase],
            frame_seconds=phase.frame_seconds,
        )
        for phase in ordered
        if booked.get(phase.phase, 0) > 0
    ]
    return allocations, remaining_seconds / 60.0


def ordered_names(working: Mapping[str, int], ordered) -> List[str]:
    return [phase.phase for phase in ordered if phase.phase in working]


def _best_window(candidate: _Candidate) -> Optional[Tuple[datetime, datetime]]:
    """Choose the eligible window with the highest peak altitude."""
    if not candidate.eligible:
        return None
    best = None
    best_score = -1.0
    for eligible in candidate.eligible:
        score = 0.0
        for interval in candidate.visibility.intervals:
            overlap = _overlap_seconds(eligible, (interval.start, interval.end))
            if overlap:
                score = max(score, interval.peak_altitude + overlap / 1e6)
        if score > best_score:
            best_score = score
            best = eligible
    return best


def _candidate_from(
    target: ProjectTarget,
    info: TargetInfo,
    horizon,
    window: NightWindow,
    project: SchedulingProject,
    moon: _MoonModel,
) -> _Candidate:
    visibility = cached_target_visibility(
        info.ra_deg,
        info.dec_deg,
        project.latitude,
        project.longitude,
        horizon,
        window,
        project.min_altitude,
    )
    eligible = _eligible_intervals(
        visibility,
        info.ra_deg,
        info.dec_deg,
        project.moon_index_limit,
        moon,
    )
    if visibility.optimal is not None:
        peak = visibility.optimal.peak_altitude
        optimal_moment = visibility.optimal.midpoint
        optimal_moon = moon.index(info.ra_deg, info.dec_deg, optimal_moment)
    else:
        peak = 0.0
        optimal_moon = 0.0

    budget_hours = sum(phase.minutes for phase in target.phases.values()) / 60.0
    priority = (
        -float(info.rating or 0.0),
        -(peak / 90.0 + optimal_moon / 100.0 + min(budget_hours / 10.0, 1.0)),
        target.object_name,
    )
    return _Candidate(
        target=target,
        info=info,
        visibility=visibility,
        eligible=eligible,
        priority=priority,
    )


def forecast_night(
    project: SchedulingProject,
    targets: Mapping[str, TargetInfo],
    horizon,
    night_date: date,
    min_window_minutes: Optional[int] = None,
) -> Forecast:
    """List each project target's window of opportunity for one night.

    ``project.slot_minutes`` (legacy name) is the minimum continuous window a
    target must offer; it is not a fixed exposure length.
    """
    calc = AstronomicalCalculator()
    moon = _MoonModel(calc)
    window = night_window(
        night_date,
        project.latitude,
        project.longitude,
        project.twilight_altitude,
        project.gmt_offset,
        calculator=calc,
    )
    minimum = float(
        min_window_minutes
        if min_window_minutes is not None
        else project.slot_minutes
    )

    if window is None:
        return Forecast(
            night_date=night_date,
            window=None,
            slots=(),
            unscheduled=tuple(
                UnscheduledTarget(target.object_name, "no dark window")
                for target in project.targets
            ),
        )

    candidates: List[_Candidate] = []
    for target in project.targets:
        info = targets.get(target.object_name)
        if info is None:
            continue
        candidates.append(
            _candidate_from(target, info, horizon, window, project, moon)
        )
    candidates.sort(key=lambda candidate: candidate.priority)

    slots: List[ForecastSlot] = []
    unscheduled: List[UnscheduledTarget] = []
    for candidate in candidates:
        if not candidate.visibility.intervals:
            unscheduled.append(
                UnscheduledTarget(candidate.target.object_name, "no visibility")
            )
            continue
        chosen = _best_window(candidate)
        if chosen is None:
            unscheduled.append(
                UnscheduledTarget(candidate.target.object_name, "moon")
            )
            continue
        start, end = chosen
        duration_minutes = (end - start).total_seconds() / 60.0
        if duration_minutes < minimum:
            unscheduled.append(
                UnscheduledTarget(
                    candidate.target.object_name,
                    f"window shorter than {minimum:.0f} minutes",
                )
            )
            continue

        midpoint = start + (end - start) / 2
        altitude, _ = calc.calculate_altitude_azimuth(
            candidate.info.ra_deg / 15.0,
            candidate.info.dec_deg,
            midpoint,
            project.latitude,
            project.longitude,
        )
        allocations, unallocated = _allocate_window(
            candidate.target, duration_minutes
        )
        if allocations:
            dominant = max(allocations, key=lambda item: item.minutes)
            phase = dominant.phase
            budget_minutes = candidate.target.phases[phase].minutes
        else:
            phase, budget_minutes = _dominant_phase(candidate.target)
        slots.append(
            ForecastSlot(
                target_name=candidate.target.object_name,
                start=start,
                end=end,
                phase=phase,
                budget_minutes=budget_minutes,
                altitude=altitude,
                moon_separation=moon.separation(
                    candidate.info.ra_deg, candidate.info.dec_deg, midpoint
                ),
                moon_index=moon.index(
                    candidate.info.ra_deg, candidate.info.dec_deg, midpoint
                ),
                ra_deg=candidate.info.ra_deg,
                dec_deg=candidate.info.dec_deg,
                rating=candidate.info.rating,
                allocations=tuple(allocations),
                unallocated_minutes=unallocated,
            )
        )

    slots.sort(key=lambda item: (item.start, -item.rating, item.target_name))
    for target in project.targets:
        if target.object_name not in targets:
            unscheduled.append(
                UnscheduledTarget(target.object_name, "not in catalogue")
            )

    return Forecast(
        night_date=night_date,
        window=window,
        slots=tuple(slots),
        unscheduled=tuple(unscheduled),
    )
