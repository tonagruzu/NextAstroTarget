"""Tests for loading the configured horizon with fallbacks."""

from __future__ import annotations

from pathlib import Path

from src.horizon.horizon_loader import load_configured_horizon
from src.planning.settings import PlanningSettings

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_loads_repository_profile():
    settings = PlanningSettings(
        horizon_file=REPO_ROOT / "Matarnia_Horizon.hrz",
        profile_workbook=None,
    )
    result = load_configured_horizon(settings)
    assert result.warning is None
    assert result.path == REPO_ROOT / "Matarnia_Horizon.hrz"
    assert result.profile.altitude_at(0) == 7.0


def test_missing_file_falls_back_flat(tmp_path):
    path = tmp_path / "missing.hrz"
    settings = PlanningSettings(horizon_file=path, profile_workbook=None)
    result = load_configured_horizon(settings)
    assert result.warning is not None
    assert str(path) in result.warning
    assert result.profile.altitude_at(123) == 0.0


def test_malformed_file_falls_back_flat(tmp_path):
    path = tmp_path / "bad.hrz"
    path.write_text("#Az El\n0 10\nbroken\n180 10\n", encoding="utf-8")
    settings = PlanningSettings(horizon_file=path, profile_workbook=None)
    result = load_configured_horizon(settings)
    assert result.warning is not None
    assert "bad.hrz" in result.warning
    assert result.profile.altitude_at(0) == 0.0


def test_unconfigured_horizon_warns():
    settings = PlanningSettings(horizon_file=None, profile_workbook=None)
    result = load_configured_horizon(settings)
    assert result.warning is not None
    assert result.path is None
    assert result.profile.altitude_at(0) == 0.0
