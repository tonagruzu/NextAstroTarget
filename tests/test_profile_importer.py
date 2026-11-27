"""Tests for strategy-workbook import and designation matching."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import openpyxl
import pytest

from src.database.planning_repository import PlanningRepository
from src.planning.models import ImagingProfile
from src.planning.profile_importer import (
    ProfileImportError,
    build_lookup,
    canonical_key,
    default_phase_budgets,
    import_profiles,
    split_designations,
)


def test_canonical_keys():
    assert canonical_key("IC 0434") == "IC434"
    assert canonical_key("IC434") == "IC434"
    assert canonical_key("Sh2-155") == "SH2-155"
    assert canonical_key("M 042") == "M42"
    assert canonical_key("NGC 2024") == "NGC2024"


def test_split_multi_designations():
    assert split_designations("IC 434 + NGC 2024") == ["IC434", "NGC2024"]
    assert split_designations("Sh2-155") == ["SH2-155"]


def test_build_lookup_uses_names_alternatives_and_nicknames():
    by_designation, by_nickname, primary = build_lookup(
        [
            ("IC 0434", "Horsehead Nebula", "Barnard33"),
            ("NGC 2024", "Flame Nebula", ""),
        ]
    )
    assert by_designation["IC434"] == {"IC 0434"}
    assert by_designation["BARNARD33"] == {"IC 0434"}
    assert primary["IC434"] == {"IC 0434"}
    assert by_nickname["HORSEHEAD NEBULA"] == {"IC 0434"}


def make_workbook(path: Path) -> Path:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Katalog DSO (Bortle 6)"
    sheet.append(["KATALOG 82 WYSELEKCJONOWANYCH OBIEKTÓW"])
    sheet.append([])
    sheet.append(
        [
            "Miesiąc",
            "Nr",
            "Katalog",
            "Nazwa obiektu",
            "Rozmiar",
            "Ocena",
            "Rekomendacja filtrów NB",
            "Proporcja NB",
            "Udział Ha/OIII",
            "Klatka NB [s]",
            "Wskazania HDR (NB)",
            "Integracja NB [h]",
            "Czas Ha/OIII [h]",
            "Czas SII/OIII [h]",
            "Klatki Ha/OIII [szt.]",
            "Klatki SII/OIII [szt.]",
            "Klatki NB razem [szt.]",
            "Klatka UV/IR [s]",
            "Czas UV/IR [min]",
            "Klatki UV/IR [szt.]",
            "Łączny czas NB+RGB [h]",
            "Łączne klatki [szt.]",
            "Uzasadnienie strategii NB + HDR + UV/IR Cut (Bortle 6)",
            "Uwagi sesyjne",
            "Widoczność (Matarnia)",
            "Maks. wys. (w nocy)",
            "Czas ponad przeszkodą [h]",
            "Optymalne okno (czas lokalny)",
            "Analiza widoczności i przeszkód (Matarnia_Horizon.hrz)",
        ]
    )
    sheet.append(
        [
            "Grudzień",
            1,
            "IC 434 + NGC 2024",
            "Koński Łeb i Płomień",
            "60'×40'",
            "5★",
            "Oba filtry (SHO / ForaxX)",
            "60/40",
            "60/40",
            180,
            "WYMAGANY: 20×30s HDR",
            8,
            None,
            None,
            None,
            None,
            None,
            15,
            45,
            None,
            8,
            None,
            "Silna separacja",
            "SHO",
            "TAK",
            "33.2° (S)",
            8.8,
            "18:10–01:40",
            None,
        ]
    )
    sheet.append(
        [
            "Grudzień",
            2,
            "Sh2-155",
            "Mgławica Grota",
            "50'×30'",
            "4★",
            "Oba filtry (SHO / ForaxX)",
            None,
            None,
            180,
            None,
            10,
            6,
            4,
            None,
            None,
            None,
            30,
            30,
            None,
            10,
            None,
            "Bogate filary",
            "SHO",
            "TAK",
            "81.8° (N)",
            11.3,
            "17:55–05:10",
            None,
        ]
    )
    sheet.append(
        [
            "Grudzień",
            3,
            "XYZ 999",
            "Unknown Object",
            "10'",
            "3★",
            "Tylko Ha/OIII (HOO)",
            None,
            None,
            180,
            None,
            5,
            None,
            None,
            None,
            None,
            None,
            30,
            30,
            None,
            5,
            None,
            "Unmatched",
            "",
            "NIE",
            "20°",
            1.0,
            "20:00–22:00",
            None,
        ]
    )
    # Duplicate with a larger integration total should win.
    sheet.append(
        [
            "Styczeń",
            1,
            "IC 0434",
            "Koński Łeb",
            "60'×40'",
            "5★",
            "Oba filtry (SHO / ForaxX)",
            None,
            None,
            180,
            None,
            12,
            8,
            4,
            None,
            None,
            None,
            15,
            45,
            None,
            12,
            None,
            "Better row",
            "SHO",
            "TAK",
            "33.2° (S)",
            8.8,
            "18:10–01:40",
            None,
        ]
    )
    workbook.save(path)
    return path


def seed_catalogue(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE Main (
                [Imm Deep Sky Compendium -  2023 - 4th Edition] TEXT,
                [Unnamed: 16] TEXT,
                [Unnamed: 17] TEXT
            )
            """
        )
        connection.executemany(
            "INSERT INTO Main VALUES (?, ?, ?)",
            [
                ("IC 0434", "Horsehead Nebula", "Barnard33"),
                ("NGC 2024", "Flame Nebula", ""),
                ("Sh2-155", "Cave Nebula", "Caldwell9"),
            ],
        )


def test_import_profiles_end_to_end(tmp_path):
    db_path = tmp_path / "astro.db"
    repository = PlanningRepository(db_path)
    repository.ensure_schema()
    seed_catalogue(db_path)
    workbook = make_workbook(tmp_path / "catalog.xlsx")

    summary = import_profiles(workbook, db_path, repository=repository)

    assert summary.imported == 3
    assert summary.matched_rows == 3
    assert summary.unmatched_rows == 1
    assert summary.ambiguous == 0
    assert "XYZ 999" in summary.unmatched

    horsehead = repository.get_profile("IC 0434")
    assert horsehead is not None
    assert horsehead.total_hours == 12
    assert horsehead.nb_ha_oiii_hours == 8
    assert horsehead.nb_proportion == "60:40"
    assert "WYMAGANY" in horsehead.hdr_notes
    flame = repository.get_profile("NGC 2024")
    assert flame is not None
    assert flame.catalog == "IC 434 + NGC 2024"
    cave = repository.get_profile("Sh2-155")
    assert cave.rating == 4


def test_import_failure_leaves_existing_profiles(tmp_path):
    db_path = tmp_path / "astro.db"
    repository = PlanningRepository(db_path)
    repository.ensure_schema()
    seed_catalogue(db_path)
    repository.replace_profiles([ImagingProfile(object_name="IC 0434", rating=5)])

    with pytest.raises(ProfileImportError):
        import_profiles(tmp_path / "missing.xlsx", db_path, repository=repository)

    profile = repository.get_profile("IC 0434")
    assert profile is not None
    assert profile.rating == 5


def test_unrecognised_workbook_is_rejected(tmp_path):
    workbook = openpyxl.Workbook()
    workbook.active.title = "Something else"
    path = tmp_path / "other.xlsx"
    workbook.save(path)
    db_path = tmp_path / "astro.db"
    PlanningRepository(db_path).ensure_schema()
    with pytest.raises(ProfileImportError, match="Katalog DSO"):
        import_profiles(path, db_path)


def test_parse_nb_ratio_formula_and_text():
    from src.planning.profile_importer import parse_nb_ratio

    assert parse_nb_ratio('=IF(G5="Tylko Ha/OIII (HOO)", "1:0 (HOO)", "1:1.5")') == (
        0.4,
        0.6,
        "1:1.5",
    )
    assert parse_nb_ratio("1:2")[0] == pytest.approx(1 / 3)
    assert parse_nb_ratio("1:0 (HOO)")[0] == 1.0
    assert parse_nb_ratio("60/40")[0] == pytest.approx(0.6)
    assert parse_nb_ratio(None, "Tylko Ha/OIII (HOO)")[0] == 1.0


def test_default_budgets_use_proportion_when_hours_missing():
    from src.planning.profile_importer import default_phase_budgets

    profile = ImagingProfile(
        object_name="IC 0434",
        nb_filters="Oba filtry",
        nb_proportion="1:1.5",
        nb_integration_hours=8,
        nb_frame_seconds=180,
        rgb_phase_minutes=45,
        rgb_frame_seconds=15,
    )
    budgets = default_phase_budgets(profile)
    assert budgets["NB Ha/OIII"].minutes == pytest.approx(192)
    assert budgets["NB SII/OIII"].minutes == pytest.approx(288)


def test_repository_workbook_has_82_strategy_rows():
    path = Path(__file__).resolve().parents[1] / "Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx"
    from src.planning.profile_importer import read_workbook

    rows = read_workbook(path)
    assert len(rows) == 82
    assert any(row.catalog == "IC 434 + NGC 2024" for row in rows)


def test_default_phase_budgets_split_total():
    profile = ImagingProfile(
        object_name="IC 0434",
        nb_frame_seconds=180,
        nb_integration_hours=8,
        total_hours=8,
    )
    budgets = default_phase_budgets(profile)
    assert budgets["NB Ha/OIII"].minutes == 240
    assert budgets["NB Ha/OIII"].frames() == 80
    assert budgets["NB SII/OIII"].minutes == 240
    assert "UV/IR" not in budgets


def test_default_phase_budgets_prefer_explicit_phases():
    profile = ImagingProfile(
        object_name="Sh2-155",
        nb_frame_seconds=180,
        nb_ha_oiii_hours=6,
        nb_sii_oiii_hours=4,
        rgb_frame_seconds=30,
        rgb_phase_minutes=45,
    )
    budgets = default_phase_budgets(profile)
    assert budgets["NB Ha/OIII"].minutes == 360
    assert budgets["NB SII/OIII"].minutes == 240
    assert budgets["UV/IR"].minutes == 45
    assert budgets["UV/IR"].frames() == 90
