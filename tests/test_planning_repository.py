"""Tests for the planning SQLite repository."""

from __future__ import annotations

from datetime import date

import pytest

from src.database.planning_repository import PlanningRepository
from src.planning.models import (
    ImagingProfile,
    PhaseBudget,
    ProjectTarget,
    SchedulingProject,
)


@pytest.fixture()
def repo(tmp_path):
    repository = PlanningRepository(tmp_path / "planning.db")
    repository.ensure_schema()
    return repository


def make_project(name="2026-12 December", **overrides):
    values = dict(
        name=name,
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        latitude=54.38,
        longitude=18.49,
        gmt_offset=1.0,
        horizon_path="Matarnia_Horizon.hrz",
    )
    values.update(overrides)
    return SchedulingProject(**values)


def test_schema_is_idempotent(repo):
    repo.ensure_schema()
    with repo._connect() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        version = connection.execute(
            "SELECT value FROM app_settings WHERE key = 'planning_schema_version'"
        ).fetchone()[0]
    assert {
        "target_flags",
        "target_imaging_profiles",
        "scheduling_projects",
        "project_targets",
        "project_target_phases",
    } <= tables
    assert version == "1"


def test_session_candidate_flags_round_trip(repo):
    repo.set_session_candidate("IC 0405", True)
    repo.set_session_candidate("NGC 2174", True)
    assert repo.get_session_candidates() == {"IC 0405", "NGC 2174"}
    assert repo.is_session_candidate("IC 0405")
    repo.set_session_candidate("IC 0405", False)
    assert repo.get_session_candidates() == {"NGC 2174"}
    assert repo.clear_session_candidates() == 1
    assert repo.get_session_candidates() == set()


def test_project_round_trip_with_targets_and_budgets(repo):
    target = ProjectTarget(
        object_name="IC 0405",
        phases={
            "NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180),
            "UV/IR": PhaseBudget("UV/IR", 30, 30),
        },
    )
    project = make_project(targets=[target])
    project_id = repo.create_project(project)

    loaded = repo.get_project(project_id)
    assert loaded is not None
    assert loaded.name == "2026-12 December"
    assert loaded.period_start == date(2026, 12, 1)
    assert loaded.slot_minutes == 60
    assert len(loaded.targets) == 1
    entry = loaded.targets[0]
    assert entry.object_name == "IC 0405"
    assert entry.phases["NB Ha/OIII"].frames() == 160
    assert entry.phases["UV/IR"].minutes == 30


def test_project_list_reports_target_count(repo):
    project_id = repo.create_project(make_project())
    repo.add_target(project_id, "IC 0405")
    repo.add_target(project_id, "NGC 2174")
    summaries = repo.list_projects()
    assert len(summaries) == 1
    assert summaries[0].target_count == 2
    assert summaries[0].id == project_id


def test_duplicate_project_name_is_rejected(repo):
    repo.create_project(make_project())
    with pytest.raises(ValueError, match="already exists"):
        repo.create_project(make_project())


def test_invalid_period_is_rejected(repo):
    project = make_project(
        period_start=date(2026, 12, 31), period_end=date(2026, 12, 1)
    )
    with pytest.raises(ValueError, match="end date"):
        repo.create_project(project)


def test_update_and_delete_project(repo):
    project_id = repo.create_project(make_project())
    project = repo.get_project(project_id)
    project.name = "2027-01 January"
    project.slot_minutes = 45
    repo.update_project(project)
    assert repo.get_project(project_id).name == "2027-01 January"
    assert repo.get_project(project_id).slot_minutes == 45
    assert repo.delete_project(project_id)
    assert repo.get_project(project_id) is None


def test_delete_project_cascades_targets_and_phases(repo):
    project = make_project(
        targets=[
            ProjectTarget(
                object_name="IC 0405",
                phases={"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 60, 180)},
            )
        ]
    )
    project_id = repo.create_project(project)
    repo.delete_project(project_id)
    with repo._connect() as connection:
        targets = connection.execute("SELECT COUNT(*) FROM project_targets").fetchone()[0]
        phases = connection.execute(
            "SELECT COUNT(*) FROM project_target_phases"
        ).fetchone()[0]
    assert targets == 0
    assert phases == 0


def test_add_remove_reorder_targets(repo):
    project_id = repo.create_project(make_project())
    repo.add_target(project_id, "IC 0405")
    repo.add_target(project_id, "IC 0443")
    repo.add_target(project_id, "NGC 2174")
    assert [t.object_name for t in repo.get_project(project_id).targets] == [
        "IC 0405",
        "IC 0443",
        "NGC 2174",
    ]

    repo.reorder_targets(project_id, ["NGC 2174", "IC 0405", "IC 0443"])
    assert [t.object_name for t in repo.get_project(project_id).targets] == [
        "NGC 2174",
        "IC 0405",
        "IC 0443",
    ]

    with pytest.raises(ValueError, match="must match"):
        repo.reorder_targets(project_id, ["IC 0405"])

    assert repo.remove_target(project_id, "IC 0405")
    assert [t.object_name for t in repo.get_project(project_id).targets] == [
        "NGC 2174",
        "IC 0443",
    ]


def test_duplicate_target_is_rejected(repo):
    project_id = repo.create_project(make_project())
    repo.add_target(project_id, "IC 0405")
    with pytest.raises(ValueError, match="already in this project"):
        repo.add_target(project_id, "IC 0405")


def test_add_target_accepts_phase_mapping(repo):
    project_id = repo.create_project(make_project())
    target_id = repo.add_target(
        project_id,
        "IC 0405",
        {"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 60, 180)},
    )
    target = repo.get_project(project_id).targets[0]
    assert target.id == target_id
    assert target.phases["NB Ha/OIII"].frames() == 20


def test_phase_budget_update_and_removal(repo):
    project_id = repo.create_project(make_project())
    target_id = repo.add_target(project_id, "IC 0405")
    repo.set_phase_budget(target_id, "NB Ha/OIII", 120, 180)
    repo.set_phase_budget(target_id, "UV/IR", 30, 30)
    target = repo.get_project(project_id).targets[0]
    assert target.phases["NB Ha/OIII"].frames() == 40
    assert target.phases["UV/IR"].frames() == 60

    repo.set_phase_budget(target_id, "UV/IR", 0, 30)
    target = repo.get_project(project_id).targets[0]
    assert "UV/IR" not in target.phases


def test_derived_strategy_and_workbook_precedence(repo):
    derived = ImagingProfile(
        object_name="NGC 7000",
        nb_filters="Ha/OIII + SII/OIII",
        nb_ha_oiii_hours=4,
        nb_sii_oiii_hours=2,
        rgb_phase_minutes=30,
        origin="derived",
        confidence=0.72,
        explanation="test",
        algorithm_version="1.0",
    )
    repo.save_derived_strategy(derived)
    effective = repo.get_effective_profile("NGC 7000")
    assert effective is not None
    assert effective.origin == "derived"
    assert effective.confidence == 0.72

    repo.replace_profiles(
        [ImagingProfile(object_name="NGC 7000", nb_filters="workbook", rating=5)]
    )
    effective = repo.get_effective_profile("NGC 7000")
    assert effective.nb_filters == "workbook"
    assert effective.origin == "workbook"

    assert repo.delete_derived_strategy("NGC 7000")


def test_replace_and_read_profiles(repo):
    profiles = [
        ImagingProfile(
            object_name="IC 0405",
            catalog="IC 405",
            display_name="Flaming Star",
            rating=5,
            nb_filters="BOTH",
            nb_frame_seconds=180,
            nb_integration_hours=10,
            source_file="catalog.xlsx",
            imported_at="2026-01-01T00:00:00+00:00",
        )
    ]
    assert repo.replace_profiles(profiles) == 1
    profile = repo.get_profile("IC 0405")
    assert profile is not None
    assert profile.nb_frame_seconds == 180
    assert profile.rating == 5
    assert repo.get_profile("NGC 2174") is None

    repo.replace_profiles([])
    assert repo.get_profile("IC 0405") is None
