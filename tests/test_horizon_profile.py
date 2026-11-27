"""Tests for horizon profile parsing and interpolation."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.horizon.horizon_profile import HorizonProfile, HorizonProfileError

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_parse_repository_profile():
    profile = HorizonProfile.from_file(REPO_ROOT / "Matarnia_Horizon.hrz")
    assert len(profile) == 28
    assert profile.altitude_at(0.0) == pytest.approx(7.0)
    assert profile.altitude_at(82.0) == pytest.approx(43.0)


def test_interpolates_between_points():
    profile = HorizonProfile.from_points([(0, 0), (180, 20), (200, 30), (350, 0)])
    assert profile.altitude_at(190.0) == pytest.approx(25.0)


def test_interpolates_across_north_wrap():
    profile = HorizonProfile.from_points([(10, 0), (180, 10), (350, 20)])
    assert profile.altitude_at(0.0) == pytest.approx(10.0)
    assert profile.altitude_at(360.0) == pytest.approx(10.0)
    assert profile.altitude_at(720.0) == pytest.approx(10.0)


def test_exact_point_is_returned_unchanged():
    profile = HorizonProfile.from_points([(0, 1), (180, 22), (359, 3)])
    assert profile.altitude_at(180.0) == pytest.approx(22.0)


def test_tolerates_comments_blank_lines_and_commas(tmp_path):
    path = tmp_path / "site.hrz"
    path.write_text(
        "#Az El\n"
        "\n"
        "0, 5\n"
        "180 15\n"
        "359\t4\n",
        encoding="utf-8",
    )
    profile = HorizonProfile.from_file(path)
    assert profile.altitude_at(0) == pytest.approx(5.0)


def test_flat_profile_is_zero():
    profile = HorizonProfile.flat()
    assert profile.altitude_at(0) == 0.0
    assert profile.altitude_at(123) == 0.0


def test_rejects_bad_line(tmp_path):
    path = tmp_path / "bad.hrz"
    path.write_text("0 5\nnot a pair here\n180 15\n", encoding="utf-8")
    with pytest.raises(HorizonProfileError, match="expected 'azimuth elevation'"):
        HorizonProfile.from_file(path)


def test_rejects_non_numeric(tmp_path):
    path = tmp_path / "bad.hrz"
    path.write_text("0 x\n180 15\n359 4\n", encoding="utf-8")
    with pytest.raises(HorizonProfileError, match="non-numeric"):
        HorizonProfile.from_file(path)


def test_rejects_out_of_range_values(tmp_path):
    path = tmp_path / "bad.hrz"
    path.write_text("0 5\n400 15\n359 4\n", encoding="utf-8")
    with pytest.raises(HorizonProfileError, match="outside"):
        HorizonProfile.from_file(path)


def test_rejects_duplicate_azimuths_with_different_elevations():
    with pytest.raises(HorizonProfileError, match="conflicting elevations"):
        HorizonProfile.from_points([(0, 5), (180, 10), (180, 20), (359, 4)])


def test_ignores_duplicate_points_with_same_value():
    profile = HorizonProfile.from_points([(0, 5), (180, 10), (180, 10), (359, 4)])
    assert len(profile) == 3


def test_rejects_too_few_points():
    with pytest.raises(HorizonProfileError, match="at least 3"):
        HorizonProfile.from_points([(0, 0), (180, 0)])


def test_missing_file_reports_path(tmp_path):
    path = tmp_path / "absent.hrz"
    with pytest.raises(HorizonProfileError, match="absent.hrz"):
        HorizonProfile.from_file(path)
