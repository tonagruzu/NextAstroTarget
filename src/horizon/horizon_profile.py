"""Local obstruction-horizon profile parsing and interpolation.

The file format is the common ``.hrz`` layout: a ``#`` comment header, then one
``azimuth elevation`` pair per line in degrees. Azimuth is 0° at north and
increases eastward, matching NINA/Stellarium and the application's own
altitude/azimuth calculations.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence, Tuple

Point = Tuple[float, float]

MIN_POINTS = 3
MIN_ELEVATION = -10.0
MAX_ELEVATION = 90.0


class HorizonProfileError(ValueError):
    """Raised when a horizon profile cannot be parsed or is not usable."""


@dataclass(frozen=True)
class HorizonProfile:
    """An interpolated obstruction horizon."""

    points: Tuple[Point, ...]

    def __post_init__(self) -> None:
        if len(self.points) < MIN_POINTS:
            raise HorizonProfileError(
                f"horizon profile needs at least {MIN_POINTS} points, got {len(self.points)}"
            )
        azimuths = [point[0] for point in self.points]
        if len(set(azimuths)) != len(azimuths):
            raise HorizonProfileError("horizon profile has duplicate azimuths")
        if azimuths != sorted(azimuths):
            raise HorizonProfileError("horizon profile points are not sorted by azimuth")

    @classmethod
    def from_points(cls, points: Iterable[Sequence[float]]) -> "HorizonProfile":
        """Build a profile from ``(azimuth, elevation)`` pairs."""
        normalized = []
        for index, pair in enumerate(points, start=1):
            if len(pair) != 2:
                raise HorizonProfileError(f"point {index} does not have two values")
            try:
                azimuth = float(pair[0])
                elevation = float(pair[1])
            except (TypeError, ValueError) as exc:
                raise HorizonProfileError(
                    f"point {index} is not numeric: {pair!r}"
                ) from exc
            if math.isnan(azimuth) or math.isnan(elevation):
                raise HorizonProfileError(f"point {index} is not a number")
            if azimuth == 360.0:
                azimuth = 0.0
            if not 0.0 <= azimuth < 360.0:
                raise HorizonProfileError(
                    f"point {index} azimuth {azimuth} is outside [0, 360)"
                )
            if not MIN_ELEVATION <= elevation <= MAX_ELEVATION:
                raise HorizonProfileError(
                    f"point {index} elevation {elevation} is outside "
                    f"[{MIN_ELEVATION}, {MAX_ELEVATION}]"
                )
            normalized.append((azimuth, elevation))

        normalized.sort(key=lambda item: item[0])
        deduped: list[Point] = []
        for azimuth, elevation in normalized:
            if deduped and deduped[-1][0] == azimuth:
                if deduped[-1][1] != elevation:
                    raise HorizonProfileError(
                        f"conflicting elevations for azimuth {azimuth}"
                    )
                continue
            deduped.append((azimuth, elevation))

        return cls(tuple(deduped))

    @classmethod
    def from_file(cls, path: Path | str) -> "HorizonProfile":
        """Parse a ``.hrz`` file."""
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise HorizonProfileError(f"cannot read horizon profile {path}: {exc}") from exc

        points: list[Point] = []
        for line_number, raw_line in enumerate(text.splitlines(), start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            tokens = line.replace(",", " ").split()
            if len(tokens) != 2:
                raise HorizonProfileError(
                    f"{path}:{line_number}: expected 'azimuth elevation', got {raw_line!r}"
                )
            try:
                azimuth = float(tokens[0])
                elevation = float(tokens[1])
            except ValueError as exc:
                raise HorizonProfileError(
                    f"{path}:{line_number}: non-numeric value in {raw_line!r}"
                ) from exc
            points.append((azimuth, elevation))

        try:
            return cls.from_points(points)
        except HorizonProfileError as exc:
            raise HorizonProfileError(f"{path}: {exc}") from exc

    @classmethod
    def flat(cls) -> "HorizonProfile":
        """A zero-elevation horizon used when no profile is available."""
        return cls(((0.0, 0.0), (180.0, 0.0), (359.999, 0.0)))

    def altitude_at(self, azimuth: float) -> float:
        """Interpolated obstruction elevation for an azimuth in degrees."""
        if math.isnan(azimuth):
            raise ValueError("azimuth must be a number")
        azimuth = azimuth % 360.0
        azimuths = [point[0] for point in self.points]

        index = bisect.bisect_left(azimuths, azimuth)
        if index < len(azimuths) and math.isclose(
            azimuths[index], azimuth, abs_tol=1e-9
        ):
            return self.points[index][1]

        if index == 0:
            left_az, left_el = self.points[-1]
            right_az, right_el = self.points[0]
            right_az += 360.0
            azimuth += 360.0
        elif index == len(azimuths):
            left_az, left_el = self.points[-1]
            right_az, right_el = self.points[0]
            right_az += 360.0
        else:
            left_az, left_el = self.points[index - 1]
            right_az, right_el = self.points[index]

        span = right_az - left_az
        if span == 0:
            return left_el
        return left_el + (right_el - left_el) * (azimuth - left_az) / span

    def __len__(self) -> int:
        return len(self.points)
