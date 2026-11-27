"""Tests for the Target Scheduler hand-off worksheet."""

from __future__ import annotations

from datetime import date

from src.planning.forecast import TargetInfo
from src.planning.models import ImagingProfile, PhaseBudget, ProjectTarget, SchedulingProject
from src.planning.ts_worksheet import build_worksheet, format_dec, format_ra


def make_project(**overrides):
    values = dict(
        name="2026-12 December",
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 31),
        latitude=54.38,
        longitude=18.49,
        gmt_offset=1.0,
        horizon_path="Matarnia_Horizon.hrz",
        twilight_altitude=-18.0,
        min_altitude=30.0,
        slot_minutes=60,
        priority=1,
        state=1,
    )
    values.update(overrides)
    return SchedulingProject(**values)


def test_format_sexagesimal():
    assert format_ra(85.2458333333) == "05h 40m 59s"
    assert format_dec(-2.4583333333) == "-02° 27′ 30″"
    assert format_dec(41.26875) == "+41° 16′ 08″"


def test_project_and_target_sections():
    project = make_project(
        targets=[
            ProjectTarget(
                "IC 0405",
                phases={
                    "NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180),
                    "UV/IR": PhaseBudget("UV/IR", 30, 30),
                },
            )
        ]
    )
    worksheet = build_worksheet(
        project,
        {"IC 0405": TargetInfo("IC 0405", 79.1208333, 34.3566667, 5)},
        {"NB Ha/OIII": "ALTP", "UV/IR": "UVIR"},
        profiles={
            "IC 0405": ImagingProfile(
                object_name="IC 0405",
                nb_filters="Oba filtry (SHO / ForaxX)",
                nb_ha_oiii_hours=6,
                nb_sii_oiii_hours=4,
                nb_frame_seconds=180,
                rgb_frame_seconds=15,
                rgb_phase_minutes=45,
            )
        },
    )
    text = worksheet.as_text()
    assert "Oba filtry (SHO / ForaxX)" in text
    assert "Ha 6h (60%) / SII 4h (40%)" in text
    assert "Name: 2026-12 December" in text
    assert "State: Active" in text
    assert "Minimum Altitude: 30" in text
    assert "Use Custom Horizon: Yes" in text
    assert "RA: 05h 16m 29s" in text
    assert "180 s × 160" in text
    assert "Filter ALTP" in text
    assert "30 s × 60" in text
    assert "UVIR" in text
    assert not worksheet.warnings


def test_unmapped_filter_and_no_budget_are_reported():
    project = make_project(
        targets=[
            ProjectTarget(
                "IC 0405",
                phases={"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180)},
            ),
            ProjectTarget("NGC 2174"),
        ]
    )
    worksheet = build_worksheet(
        project,
        {
            "IC 0405": TargetInfo("IC 0405", 79.1, 34.3, 5),
            "NGC 2174": TargetInfo("NGC 2174", 92.3, 20.6, 4),
        },
        {},
    )
    text = worksheet.as_text()
    assert "(unmapped)" in text
    assert "no phase budget" in text
    assert any("not mapped" in warning for warning in worksheet.warnings)
    assert any("no phase budget" in warning for warning in worksheet.warnings)


def test_target_missing_from_catalogue_is_reported():
    project = make_project(targets=[ProjectTarget("Missing")])
    worksheet = build_worksheet(project, {}, {})
    assert "not in the catalogue" in worksheet.as_text()
    assert any("not in the catalogue" in warning for warning in worksheet.warnings)


def test_csv_matches_displayed_rows():
    project = make_project(
        targets=[
            ProjectTarget(
                "IC 0405",
                phases={"NB Ha/OIII": PhaseBudget("NB Ha/OIII", 480, 180)},
            )
        ]
    )
    worksheet = build_worksheet(
        project,
        {"IC 0405": TargetInfo("IC 0405", 79.1, 34.3, 5)},
        {"NB Ha/OIII": "ALTP"},
    )
    csv_text = worksheet.as_csv()
    assert "Section,Target,Field,Value,Detail" in csv_text
    assert "Project,,Name,2026-12 December" in csv_text
    assert "Targets,IC 0405,RA," in csv_text
    assert "Exposure plans,IC 0405,NB Ha/OIII,180 s × 160" in csv_text


def test_twilight_level_mapping():
    assert "Nighttime" in build_worksheet(
        make_project(twilight_altitude=-18), {}, {}
    ).as_text()
    assert "Astronomical" in build_worksheet(
        make_project(twilight_altitude=-12), {}, {}
    ).as_text()
    assert "Nautical" in build_worksheet(
        make_project(twilight_altitude=-6), {}, {}
    ).as_text()
    assert "Civil" in build_worksheet(
        make_project(twilight_altitude=0), {}, {}
    ).as_text()
