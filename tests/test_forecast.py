"""Tests for the night forecast."""

from __future__ import annotations

from datetime import date, timedelta
from random import Random

from src.horizon.horizon_profile import HorizonProfile
from src.planning.forecast import (
    FILTER_CYCLE_FRAMES,
    TargetInfo,
    _allocate_window,
    forecast_night,
)
from src.planning.models import PhaseBudget, ProjectTarget, SchedulingProject


def make_project(**overrides):
    values = dict(
        name="2026-03 March",
        period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 31),
        latitude=54.38,
        longitude=18.49,
        gmt_offset=1.0,
        twilight_altitude=-18.0,
        min_altitude=30.0,
        slot_minutes=60,
    )
    values.update(overrides)
    return SchedulingProject(**values)


def targets():
    return {
        "Polaris": TargetInfo("Polaris", 37.95, 89.26, 5),
        "South": TargetInfo("South", 180.0, 0.0, 4),
        "Below": TargetInfo("Below", 100.0, -80.0, 5),
    }


def test_forecast_reports_windows_of_opportunity():
    project = make_project(
        targets=[
            ProjectTarget("Polaris"),
            ProjectTarget("South"),
            ProjectTarget("Below"),
        ]
    )
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    assert forecast.window is not None
    assert len(forecast.slots) == 2
    for slot in forecast.slots:
        assert forecast.window.start <= slot.start < slot.end <= forecast.window.end
    reasons = {item.target_name: item.reason for item in forecast.unscheduled}
    assert reasons == {"Below": "no visibility"}


def test_minimum_window_filters_short_targets():
    project = make_project(
        slot_minutes=600,
        targets=[ProjectTarget("Polaris"), ProjectTarget("South")],
    )
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    assert forecast.slots == ()
    reasons = {item.target_name: item.reason for item in forecast.unscheduled}
    assert reasons["Polaris"] == "window shorter than 600 minutes"


def test_window_matches_full_visibility_for_circumpolar_target():
    project = make_project(targets=[ProjectTarget("Polaris")])
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    slot = forecast.slots[0]
    assert slot.start == forecast.window.start
    assert slot.end == forecast.window.end
    assert slot.duration_hours == forecast.window.duration_hours


def test_window_starts_when_target_clears_obstruction():
    horizon = HorizonProfile.from_points(
        [(0, 0), (45, 0), (90, 60), (135, 0), (180, 0), (270, 0), (359, 0)]
    )
    project = make_project(
        slot_minutes=30,
        targets=[ProjectTarget("South")],
    )
    forecast = forecast_night(
        project,
        {"South": TargetInfo("South", 180.0, 0.0, 4)},
        horizon,
        date(2026, 3, 20),
    )
    slot = forecast.slots[0]
    assert slot.start > forecast.window.start + timedelta(minutes=5)
    assert slot.end <= forecast.window.end


def test_no_dark_window_in_summer():
    project = make_project(
        period_start=date(2026, 6, 1),
        period_end=date(2026, 6, 30),
        targets=[ProjectTarget("Polaris")],
    )
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 6, 21)
    )
    assert forecast.window is None
    assert forecast.slots == ()
    assert forecast.unscheduled[0].reason == "no dark window"


def test_moon_limit_excludes_target():
    project = make_project(
        moon_index_limit=100.0,
        targets=[ProjectTarget("Polaris")],
    )
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    assert forecast.slots == ()
    assert forecast.unscheduled[0].reason == "moon"


def test_slot_reports_conditions_and_dominant_phase():
    target = ProjectTarget(
        "Polaris",
        phases={
            "NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180),
            "UV/IR": PhaseBudget("UV/IR", 30, 30),
        },
    )
    project = make_project(targets=[target])
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    slot = forecast.slots[0]
    assert slot.phase == "NB Ha/OIII"
    assert slot.budget_minutes == 480
    assert slot.altitude > 30
    assert 0 <= slot.moon_index <= 100
    assert 0 <= slot.moon_separation <= 180
    assert slot.minutes > 60
    assert slot.end > slot.start


def test_circular_allocation_uses_each_filter_and_redistributes():
    target = ProjectTarget(
        "Polaris",
        phases={
            "NB Ha/OIII": PhaseBudget("NB Ha/OIII", 30, 180),
            "NB SII/OIII": PhaseBudget("NB SII/OIII", 300, 180),
            "UV/IR": PhaseBudget("UV/IR", 5, 30),
        },
    )
    allocations, unallocated = _allocate_window(target, 120)
    by_phase = {item.phase: item for item in allocations}
    assert by_phase["NB Ha/OIII"].frames == 10
    assert by_phase["UV/IR"].frames == 10
    assert by_phase["NB SII/OIII"].frames > 10
    assert sum(item.minutes for item in allocations) <= 120
    assert unallocated >= 0


def test_target_missing_from_catalogue_is_reported():
    project = make_project(targets=[ProjectTarget("Not in catalogue")])
    forecast = forecast_night(
        project, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    assert forecast.slots == ()
    assert forecast.unscheduled[0].reason == "not in catalogue"


def test_forecast_order_is_deterministic():
    project_a = make_project(
        targets=[ProjectTarget("Polaris"), ProjectTarget("South")]
    )
    project_b = make_project(
        targets=[ProjectTarget("South"), ProjectTarget("Polaris")]
    )
    first = forecast_night(
        project_a, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    second = forecast_night(
        project_b, targets(), HorizonProfile.flat(), date(2026, 3, 20)
    )
    assert [slot.target_name for slot in first.slots] == [
        slot.target_name for slot in second.slots
    ]


def test_forecast_leaves_repository_state_unchanged(tmp_path):
    from src.database.planning_repository import PlanningRepository

    repo = PlanningRepository(tmp_path / "planning.db")
    repo.ensure_schema()
    project = make_project(
        targets=[
            ProjectTarget(
                "Polaris",
                phases={"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180)},
            )
        ]
    )
    project_id = repo.create_project(project)
    loaded = repo.get_project(project_id)
    before = (
        loaded.name,
        loaded.slot_minutes,
        [(t.object_name, t.total_minutes) for t in loaded.targets],
    )
    forecast_night(loaded, targets(), HorizonProfile.flat(), date(2026, 3, 20))
    after_project = repo.get_project(project_id)
    after = (
        after_project.name,
        after_project.slot_minutes,
        [(t.object_name, t.total_minutes) for t in after_project.targets],
    )
    assert before == after


def test_forecast_does_not_mutate_project():
    project = make_project(
        targets=[
            ProjectTarget(
                "Polaris",
                phases={"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180)},
            )
        ]
    )
    before = (project.name, project.slot_minutes, len(project.targets))
    budget_before = project.targets[0].phases["NB Ha/OIII"].minutes
    forecast_night(project, targets(), HorizonProfile.flat(), date(2026, 3, 20))
    assert (project.name, project.slot_minutes, len(project.targets)) == before
    assert project.targets[0].phases["NB Ha/OIII"].minutes == budget_before
