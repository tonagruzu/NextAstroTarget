"""Tests for planning settings loading and overrides."""

from __future__ import annotations

from pathlib import Path

from src.planning.settings import PlanningSettings, parse_filter_map


def write_config(home: Path, body: str) -> Path:
    config_dir = home / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "config.ini"
    path.write_text("[Planning]\n" + body, encoding="utf-8")
    return path


def test_missing_file_uses_defaults(tmp_path):
    settings = PlanningSettings.load(home=tmp_path)
    assert settings.slot_minutes == 60
    assert settings.twilight_altitude == -18.0
    assert settings.min_altitude == 30.0
    assert settings.moon_index_limit == 0.0
    assert settings.filter_map == {}
    assert settings.horizon_file == tmp_path / "Matarnia_Horizon.hrz"


def test_config_values_and_relative_paths(tmp_path):
    write_config(
        tmp_path,
        "horizon_file = profiles/site.hrz\n"
        "profile_workbook = data/catalog.xlsx\n"
        "slot_minutes = 45\n"
        "twilight_altitude = -15\n"
        "min_altitude = 25\n"
        "moon_index_limit = 20\n"
        "filter_map = Ha/OIII=ALTP; SII/OIII=TRIB; UV/IR=UVIR\n",
    )
    settings = PlanningSettings.load(home=tmp_path)
    assert settings.horizon_file == tmp_path / "profiles" / "site.hrz"
    assert settings.profile_workbook == tmp_path / "data" / "catalog.xlsx"
    assert settings.slot_minutes == 45
    assert settings.twilight_altitude == -15.0
    assert settings.min_altitude == 25.0
    assert settings.moon_index_limit == 20.0
    assert settings.filter_map == {
        "Ha/OIII": "ALTP",
        "SII/OIII": "TRIB",
        "UV/IR": "UVIR",
    }


def test_app_settings_override_config(tmp_path):
    write_config(
        tmp_path,
        "slot_minutes = 45\ntwilight_altitude = -18\nfilter_map = Ha/OIII=ALTP\n",
    )
    stored = {
        "planning_slot_minutes": "90",
        "planning_twilight_altitude": "-12",
        "planning_filter_map": "Ha/OIII=TRIB",
    }
    settings = PlanningSettings.load(
        home=tmp_path, get_setting=lambda key, default: stored.get(key, default)
    )
    assert settings.slot_minutes == 90
    assert settings.twilight_altitude == -12.0
    assert settings.filter_map == {"Ha/OIII": "TRIB"}


def test_absolute_paths_are_preserved(tmp_path):
    absolute = tmp_path / "elsewhere" / "site.hrz"
    write_config(tmp_path, f"horizon_file = {absolute}\n")
    settings = PlanningSettings.load(home=tmp_path)
    assert settings.horizon_file == absolute


def test_invalid_values_fall_back_to_defaults(tmp_path):
    write_config(
        tmp_path,
        "slot_minutes = not-a-number\n"
        "twilight_altitude = 10\n"
        "min_altitude = 120\n"
        "moon_index_limit = -5\n",
    )
    settings = PlanningSettings.load(home=tmp_path)
    assert settings.slot_minutes == 60
    assert settings.twilight_altitude == -18.0
    assert settings.min_altitude == 30.0
    assert settings.moon_index_limit == 0.0


def test_empty_values_clear_paths(tmp_path):
    write_config(tmp_path, "horizon_file =\nprofile_workbook =\n")
    settings = PlanningSettings.load(home=tmp_path)
    assert settings.horizon_file is None
    assert settings.profile_workbook is None


def test_filter_map_parser_ignores_invalid_entries():
    parsed = parse_filter_map(" a = X ;; bad ; =Y ; b = Z ")
    assert parsed == {"a": "X", "b": "Z"}


def test_store_round_trip(tmp_path):
    write_config(tmp_path, "slot_minutes = 45\n")
    settings = PlanningSettings.load(home=tmp_path)
    stored = {}
    settings.store(lambda key, value: stored.__setitem__(key, value))
    assert stored["planning_slot_minutes"] == 45
    assert stored["planning_horizon_file"].endswith("Matarnia_Horizon.hrz")


def test_repository_config_has_planning_defaults():
    from pathlib import Path

    settings = PlanningSettings.load(
        config_path=Path(__file__).resolve().parents[1] / "config" / "config.ini",
        home=Path(__file__).resolve().parents[1],
    )
    assert settings.horizon_file is not None
    assert settings.horizon_file.name == "Matarnia_Horizon.hrz"
    assert settings.slot_minutes == 60
    assert settings.twilight_altitude == -18.0
