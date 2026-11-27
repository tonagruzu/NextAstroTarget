"""Planning state must survive a catalogue table refresh."""

from __future__ import annotations

import sqlite3
from datetime import date

from src.database.planning_repository import PlanningRepository
from src.planning.models import ImagingProfile, PhaseBudget, ProjectTarget, SchedulingProject


def test_planning_state_survives_main_reimport(tmp_path):
    db_path = tmp_path / "astro_targets.db"
    repository = PlanningRepository(db_path)
    repository.ensure_schema()

    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "CREATE TABLE Main ([Imm Deep Sky Compendium -  2023 - 4th Edition] TEXT)"
        )
        connection.execute("INSERT INTO Main VALUES ('IC 0405')")

    repository.set_session_candidate("IC 0405", True)
    project_id = repository.create_project(
        SchedulingProject(
            name="2026-12 December",
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 31),
            latitude=54.38,
            longitude=18.49,
        )
    )
    repository.add_target(
        project_id,
        "IC 0405",
        phases=[PhaseBudget("NB Ha/OIII", 480, 180)],
    )
    repository.replace_profiles(
        [ImagingProfile(object_name="IC 0405", nb_frame_seconds=180, rating=5)]
    )

    # Simulate DatabaseManager._create_table_from_dataframe: drop and recreate Main.
    with sqlite3.connect(db_path) as connection:
        connection.execute("DROP TABLE Main")
        connection.execute(
            "CREATE TABLE Main ([Imm Deep Sky Compendium -  2023 - 4th Edition] TEXT)"
        )
        connection.execute("INSERT INTO Main VALUES ('NGC 2174')")

    assert repository.get_session_candidates() == {"IC 0405"}
    project = repository.get_project(project_id)
    assert project is not None
    assert project.name == "2026-12 December"
    assert project.targets[0].phases["NB Ha/OIII"].frames() == 160
    assert repository.get_profile("IC 0405").rating == 5
