"""Dataclasses shared by the planning repository, forecast and worksheet."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

PHASE_LABELS = ("NB Ha/OIII", "NB SII/OIII", "UV/IR")


@dataclass
class PhaseBudget:
    """Exposure budget for one filter phase of a project target."""

    phase: str
    minutes: float
    frame_seconds: int

    def frames(self) -> int:
        if self.frame_seconds <= 0:
            return 0
        return int(self.minutes * 60 // self.frame_seconds)


@dataclass
class ProjectTarget:
    """A target in a scheduling project with its per-phase budgets."""

    object_name: str
    id: Optional[int] = None
    project_id: Optional[int] = None
    seq: int = 0
    notes: str = ""
    phases: Dict[str, PhaseBudget] = field(default_factory=dict)

    @property
    def total_minutes(self) -> float:
        return sum(phase.minutes for phase in self.phases.values())


@dataclass
class SchedulingProject:
    """A project covering a period, for example one month."""

    name: str
    period_start: date
    period_end: date
    latitude: float
    longitude: float
    id: Optional[int] = None
    priority: int = 1
    state: int = 1
    gmt_offset: float = 0.0
    horizon_path: Optional[str] = None
    twilight_altitude: float = -18.0
    min_altitude: float = 30.0
    slot_minutes: int = 60
    moon_index_limit: float = 0.0
    notes: str = ""
    targets: List[ProjectTarget] = field(default_factory=list)


@dataclass(frozen=True)
class ProjectSummary:
    """Lightweight project row for the project list."""

    id: int
    name: str
    period_start: date
    period_end: date
    priority: int
    state: int
    target_count: int


@dataclass
class ImagingProfile:
    """Per-target imaging strategy imported from the workbook."""

    object_name: str
    catalog: str = ""
    display_name: str = ""
    rating: Optional[int] = None
    nb_filters: str = ""
    nb_proportion: str = ""
    ha_share: str = ""
    hdr_notes: str = ""
    nb_frame_seconds: Optional[int] = None
    nb_integration_hours: Optional[float] = None
    nb_ha_oiii_hours: Optional[float] = None
    nb_sii_oiii_hours: Optional[float] = None
    rgb_frame_seconds: Optional[int] = None
    rgb_phase_minutes: Optional[int] = None
    total_hours: Optional[float] = None
    rationale: str = ""
    session_notes: str = ""
    source_file: str = ""
    imported_at: str = ""
    origin: str = "workbook"
    confidence: float = 1.0
    explanation: str = ""
    algorithm_version: str = ""
    inputs_json: str = ""
    derived_at: str = ""
