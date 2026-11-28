"""Equipment and sky assumptions for derived strategies."""

from __future__ import annotations

import configparser
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from src.paths import app_home

logger = logging.getLogger(__name__)

DEFAULTS = {
    "bortle": "6",
    "focal_length_mm": "456",
    "focal_ratio": "5.6",
    "camera": "ZWO ASI533MC Pro",
    "pixel_size_um": "3.76",
    "read_noise_e": "1.5",
    "gain": "100",
    "enrichment_enabled": "false",
    "enrichment_timeout": "8",
}

SETTING_KEYS = {key: f"imaging_{key}" for key in DEFAULTS}


@dataclass(frozen=True)
class ImagingSettings:
    bortle: int = 6
    focal_length_mm: float = 456.0
    focal_ratio: float = 5.6
    camera: str = "ZWO ASI533MC Pro"
    pixel_size_um: float = 3.76
    read_noise_e: float = 1.5
    gain: int = 100
    enrichment_enabled: bool = False
    enrichment_timeout: float = 8.0

    @classmethod
    def load(
        cls,
        config_path: Optional[Path] = None,
        get_setting: Optional[Callable[[str, Any], Any]] = None,
        home: Optional[Path] = None,
    ) -> "ImagingSettings":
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
            logger.warning("Could not read imaging settings %s: %s", path, exc)

        def value(key: str) -> str:
            override = None
            if get_setting is not None:
                try:
                    override = get_setting(SETTING_KEYS[key], None)
                except Exception:
                    override = None
            if override is not None and str(override).strip():
                return str(override).strip()
            return parser.get("Imaging", key, fallback=DEFAULTS[key]).strip()

        def number(key: str, cast, minimum=None, maximum=None, fallback=None):
            try:
                parsed = cast(value(key))
            except (TypeError, ValueError):
                parsed = fallback
            if parsed is None:
                parsed = cast(DEFAULTS[key])
            if minimum is not None and parsed < minimum:
                parsed = cast(DEFAULTS[key])
            if maximum is not None and parsed > maximum:
                parsed = cast(DEFAULTS[key])
            return parsed

        enrichment = value("enrichment_enabled").lower() in {"1", "true", "yes", "on"}
        return cls(
            bortle=number("bortle", int, 1, 9),
            focal_length_mm=number("focal_length_mm", float, 100, 5000),
            focal_ratio=number("focal_ratio", float, 1.0, 20.0),
            camera=value("camera"),
            pixel_size_um=number("pixel_size_um", float, 0.5, 20.0),
            read_noise_e=number("read_noise_e", float, 0.1, 20.0),
            gain=number("gain", int, 0, 1000),
            enrichment_enabled=enrichment,
            enrichment_timeout=number("enrichment_timeout", float, 1.0, 60.0),
        )
