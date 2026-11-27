"""Calibration of derived strategies against the curated workbook."""

from __future__ import annotations

import shutil
from pathlib import Path

from src.database.planning_repository import PlanningRepository
from src.planning.catalogue import load_catalogue
from src.planning.imaging_settings import ImagingSettings
from src.planning.profile_importer import import_profiles
from src.planning.strategy_derivation import derive_strategy

ROOT = Path(__file__).resolve().parents[1]


def test_end_to_end_workbook_and_derived_targets(tmp_path):
    from datetime import date

    from src.planning.models import SchedulingProject
    from src.planning.profile_importer import default_phase_budgets
    from src.planning.strategy_derivation import derive_strategy
    from src.planning.ts_worksheet import build_worksheet

    db_path = tmp_path / "astro.db"
    shutil.copy2(ROOT / "data" / "astro_targets.db", db_path)
    repository = PlanningRepository(db_path)
    repository.ensure_schema()
    import_profiles(
        ROOT / "Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx",
        db_path,
        repository=repository,
    )
    catalogue = load_catalogue(db_path)
    settings = ImagingSettings()

    project_id = repository.create_project(
        SchedulingProject(
            name="Mixed project",
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 31),
            latitude=54.38,
            longitude=18.49,
            gmt_offset=1.0,
        )
    )
    workbook_target = repository.get_profile("NGC 7000")
    repository.add_target(
        project_id, "NGC 7000", list(default_phase_budgets(workbook_target).values())
    )
    repository.add_target(project_id, "M 051")
    derived = derive_strategy(catalogue["M 051"], settings)
    repository.save_derived_strategy(derived)
    galaxy_budgets = default_phase_budgets(derived)
    galaxy_target = next(
        t for t in repository.get_project(project_id).targets if t.object_name == "M 051"
    )
    repository.set_target_phases(galaxy_target.id, galaxy_budgets.values())

    project = repository.get_project(project_id)
    workbook_after = next(t for t in project.targets if t.object_name == "NGC 7000")
    galaxy_after = next(t for t in project.targets if t.object_name == "M 051")
    assert set(galaxy_after.phases) == {"UV/IR"}
    assert "NB Ha/OIII" in workbook_after.phases
    assert repository.get_profile("NGC 7000").source_file.endswith(".xlsx")
    worksheet = build_worksheet(
        project,
        {
            "NGC 7000": __import__(
                "src.planning.forecast", fromlist=["TargetInfo"]
            ).TargetInfo("NGC 7000", 314.75, 44.33, 5),
            "M 051": __import__(
                "src.planning.forecast", fromlist=["TargetInfo"]
            ).TargetInfo("M 051", 202.47, 47.20, 5),
        },
        {},
        profiles={
            "NGC 7000": repository.get_effective_profile("NGC 7000"),
            "M 051": repository.get_effective_profile("M 051"),
        },
    )
    text = worksheet.as_text()
    assert "derived" in text
    assert "workbook" in text


def test_cygnus_loop_uses_component_profile(tmp_path):
    db_path = tmp_path / "astro.db"
    shutil.copy2(ROOT / "data" / "astro_targets.db", db_path)
    repository = PlanningRepository(db_path)
    repository.ensure_schema()
    import_profiles(
        ROOT / "Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx",
        db_path,
        repository=repository,
    )
    catalogue = load_catalogue(db_path)
    from src.planning.strategy_derivation import (
        find_region_components,
        find_region_profile,
    )

    target = catalogue["Cygnus Loop"]
    components = find_region_components(
        target, catalogue, repository.get_profiles()
    )
    names = [name for name, _, _ in components]
    assert {"NGC 6960", "NGC 6992"} <= set(names)

    regional = find_region_profile(
        target, catalogue, repository.get_profiles()
    )
    assert regional is not None
    assert regional.origin == "region"
    assert regional.source_file.startswith("region:")
    assert regional.nb_integration_hours is not None


def test_filter_class_matches_workbook_for_at_least_90_percent(tmp_path):
    db_path = tmp_path / "astro.db"
    shutil.copy2(ROOT / "data" / "astro_targets.db", db_path)
    repository = PlanningRepository(db_path)
    repository.ensure_schema()
    import_profiles(
        ROOT / "Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx",
        db_path,
        repository=repository,
    )
    catalogue = load_catalogue(db_path)
    settings = ImagingSettings()

    matched = 0
    total = 0
    for name, profile in repository.get_profiles().items():
        obj = catalogue.get(name)
        if obj is None:
            continue
        derived = derive_strategy(obj, settings)
        workbook_nb = "Oba" in profile.nb_filters or "Tylko Ha" in profile.nb_filters
        derived_nb = derived.nb_integration_hours is not None
        total += 1
        if workbook_nb == derived_nb:
            matched += 1

    assert total >= 50
    assert matched / total >= 0.9
