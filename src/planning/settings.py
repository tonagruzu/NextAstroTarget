"""Planning settings: config defaults, persisted overrides and resolved paths.

Defaults live in ``config/config.ini`` under ``[Planning]``. Values changed in the
UI are stored in the ``app_settings`` table using ``planning_*`` keys, which take
precedence over the config file.
"""

from __future__ import annotations

import configparser
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

from src.paths import app_home

logger = logging.getLogger(__name__)

DEFAULTS: Dict[str, str] = {
    "horizon_file": "Matarnia_Horizon.hrz",
    "profile_workbook": "Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx",
    "slot_minutes": "60",
    "twilight_altitude": "-18",
    "min_altitude": "30",
    "moon_index_limit": "0",
    "filter_map": "",
}

SETTING_KEYS = {
    "horizon_file": "planning_horizon_file",
    "profile_workbook": "planning_profile_workbook",
    "slot_minutes": "planning_slot_minutes",
    "twilight_altitude": "planning_twilight_altitude",
    "min_altitude": "planning_min_altitude",
    "moon_index_limit": "planning_moon_index_limit",
    "filter_map": "planning_filter_map",
}

_MISSING = object()


def parse_filter_map(value: str) -> Dict[str, str]:
    """Parse ``phase=filter;phase=filter`` into a mapping.

    Entries without ``=`` or with an empty side are ignored.
    """
    result: Dict[str, str] = {}
    for chunk in value.replace("\n", ";").split(";"):
        entry = chunk.strip()
        if not entry or "=" not in entry:
            continue
        phase, filter_name = entry.split("=", 1)
        phase = phase.strip()
        filter_name = filter_name.strip()
        if phase and filter_name:
            result[phase] = filter_name
    return result


@dataclass(frozen=True)
class PlanningSettings:
    """Resolved planning settings used by the horizon, projects and worksheet."""

    horizon_file: Optional[Path]
    profile_workbook: Optional[Path]
    slot_minutes: int = 60
    twilight_altitude: float = -18.0
    min_altitude: float = 30.0
    moon_index_limit: float = 0.0
    filter_map: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def load(
        cls,
        config_path: Optional[Path] = None,
        get_setting: Optional[Callable[[str, Any], Any]] = None,
        home: Optional[Path] = None,
    ) -> "PlanningSettings":
        """Load settings from ``config.ini`` with ``app_settings`` overrides."""
        home_dir = Path(home) if home is not None else app_home()
        path = (
            Path(config_path)
            if config_path is not None
            else home_dir / "config" / "config.ini"
        )

        parser = configparser.ConfigParser()
        try:
            parser.read(path, encoding="utf-8")
        except (OSError, configparser.Error) as exc:
            logger.warning("Could not read planning config %s: %s", path, exc)

        def raw(key: str) -> str:
            value = parser.get("Planning", key, fallback=DEFAULTS[key])
            return value.strip()

        def override(key: str):
            if get_setting is None:
                return _MISSING
            try:
                value = get_setting(SETTING_KEYS[key], None)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning("Could not read setting %s: %s", SETTING_KEYS[key], exc)
                return _MISSING
            if value is None:
                return _MISSING
            return str(value)

        def text(key: str) -> str:
            value = override(key)
            return raw(key) if value is _MISSING else value

        def number(key: str, default, cast, minimum=None, maximum=None):
            value = text(key)
            try:
                parsed = cast(value)
            except (TypeError, ValueError):
                logger.warning(
                    "Invalid planning value for %s (%r); using %r", key, value, default
                )
                return default
            if minimum is not None and parsed < minimum:
                logger.warning(
                    "Planning value for %s (%r) below %r; using %r",
                    key, parsed, minimum, default
                )
                return default
            if maximum is not None and parsed > maximum:
                logger.warning(
                    "Planning value for %s (%r) above %r; using %r",
                    key, parsed, maximum, default
                )
                return default
            return parsed

        def resolve(value: str) -> Optional[Path]:
            value = value.strip()
            if not value:
                return None
            candidate = Path(value).expanduser()
            if not candidate.is_absolute():
                candidate = home_dir / candidate
            return candidate

        return cls(
            horizon_file=resolve(text("horizon_file")),
            profile_workbook=resolve(text("profile_workbook")),
            slot_minutes=number("slot_minutes", 60, int, minimum=5),
            twilight_altitude=number(
                "twilight_altitude", -18.0, float, minimum=-90.0, maximum=0.0
            ),
            min_altitude=number("min_altitude", 30.0, float, minimum=0.0, maximum=89.0),
            moon_index_limit=number(
                "moon_index_limit", 0.0, float, minimum=0.0, maximum=100.0
            ),
            filter_map=parse_filter_map(text("filter_map")),
        )

    def store(self, set_setting: Callable[[str, Any], Any]) -> None:
        """Persist the mutable planning values through a settings setter."""
        set_setting(SETTING_KEYS["horizon_file"], str(self.horizon_file or ""))
        set_setting(
            SETTING_KEYS["profile_workbook"], str(self.profile_workbook or "")
        )
        set_setting(SETTING_KEYS["slot_minutes"], self.slot_minutes)
        set_setting(SETTING_KEYS["twilight_altitude"], self.twilight_altitude)
        set_setting(SETTING_KEYS["min_altitude"], self.min_altitude)
        set_setting(SETTING_KEYS["moon_index_limit"], self.moon_index_limit)
        set_setting(
            SETTING_KEYS["filter_map"],
            ";".join(f"{phase}={name}" for phase, name in self.filter_map.items()),
        )
