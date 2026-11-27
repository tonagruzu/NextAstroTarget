"""Loading the configured obstruction horizon with a safe fallback."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from src.horizon.horizon_profile import HorizonProfile, HorizonProfileError
from src.planning.settings import PlanningSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HorizonLoadResult:
    """Outcome of loading the configured horizon."""

    profile: HorizonProfile
    path: Optional[Path]
    warning: Optional[str] = None


def load_configured_horizon(settings: PlanningSettings) -> HorizonLoadResult:
    """Load the horizon file named by the planning settings.

    A missing, empty or malformed profile is reported as a warning and replaced
    by a flat 0° horizon so the application can still start.
    """
    path = settings.horizon_file
    if path is None:
        warning = (
            "No obstruction horizon is configured; a flat 0° horizon is used. "
            "Set [Planning] horizon_file in config.ini."
        )
        logger.warning(warning)
        return HorizonLoadResult(HorizonProfile.flat(), None, warning)

    try:
        profile = HorizonProfile.from_file(path)
        logger.info("Loaded horizon profile %s with %d points", path, len(profile))
        return HorizonLoadResult(profile, path)
    except HorizonProfileError as exc:
        warning = (
            f"Could not use horizon profile {path}: {exc}. "
            "A flat 0° horizon is used instead."
        )
        logger.warning(warning)
        return HorizonLoadResult(HorizonProfile.flat(), path, warning)
