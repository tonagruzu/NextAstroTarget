"""SQLite persistence for planning projects, target flags and imaging profiles.

The tables are additive and keyed by catalogue object name, so they survive the
destructive ``Main`` table re-import performed by ``DatabaseManager``.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from src.planning.models import (
    ImagingProfile,
    PhaseBudget,
    ProjectSummary,
    ProjectTarget,
    SchedulingProject,
)

SCHEMA_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _date_str(value) -> str:
    return _as_date(value).isoformat()


class PlanningRepository:
    """Read/write access to planning state in the application database."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def ensure_schema(self) -> None:
        """Create planning tables and the settings table if missing."""
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS target_flags (
                    object_name TEXT PRIMARY KEY,
                    session_candidate INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS target_imaging_profiles (
                    object_name TEXT PRIMARY KEY,
                    catalog TEXT,
                    display_name TEXT,
                    rating INTEGER,
                    nb_filters TEXT,
                    nb_proportion TEXT,
                    ha_share TEXT,
                    hdr_notes TEXT,
                    nb_frame_seconds INTEGER,
                    nb_integration_hours REAL,
                    nb_ha_oiii_hours REAL,
                    nb_sii_oiii_hours REAL,
                    rgb_frame_seconds INTEGER,
                    rgb_phase_minutes INTEGER,
                    total_hours REAL,
                    rationale TEXT,
                    session_notes TEXT,
                    source_file TEXT,
                    imported_at TEXT
                );

                CREATE TABLE IF NOT EXISTS derived_strategies (
                    object_name TEXT PRIMARY KEY,
                    catalog TEXT,
                    display_name TEXT,
                    rating INTEGER,
                    nb_filters TEXT,
                    nb_proportion TEXT,
                    ha_share TEXT,
                    hdr_notes TEXT,
                    nb_frame_seconds INTEGER,
                    nb_integration_hours REAL,
                    nb_ha_oiii_hours REAL,
                    nb_sii_oiii_hours REAL,
                    rgb_frame_seconds INTEGER,
                    rgb_phase_minutes INTEGER,
                    total_hours REAL,
                    rationale TEXT,
                    session_notes TEXT,
                    source_file TEXT,
                    confidence REAL NOT NULL DEFAULT 0,
                    algorithm_version TEXT,
                    explanation TEXT,
                    inputs_json TEXT,
                    derived_at TEXT
                );

                CREATE TABLE IF NOT EXISTS scheduling_projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    period_start TEXT NOT NULL,
                    period_end TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 1,
                    state INTEGER NOT NULL DEFAULT 1,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    gmt_offset REAL NOT NULL DEFAULT 0,
                    horizon_path TEXT,
                    twilight_altitude REAL NOT NULL DEFAULT -18,
                    min_altitude REAL NOT NULL DEFAULT 30,
                    slot_minutes INTEGER NOT NULL DEFAULT 60,
                    moon_index_limit REAL NOT NULL DEFAULT 0,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS project_targets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL REFERENCES scheduling_projects(id)
                        ON DELETE CASCADE,
                    object_name TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    notes TEXT,
                    UNIQUE(project_id, object_name)
                );

                CREATE TABLE IF NOT EXISTS project_target_phases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_target_id INTEGER NOT NULL REFERENCES project_targets(id)
                        ON DELETE CASCADE,
                    phase TEXT NOT NULL,
                    minutes REAL NOT NULL,
                    frame_seconds INTEGER NOT NULL,
                    UNIQUE(project_target_id, phase)
                );

                CREATE INDEX IF NOT EXISTS idx_project_targets_project
                    ON project_targets(project_id, seq);
                CREATE INDEX IF NOT EXISTS idx_project_target_phases_target
                    ON project_target_phases(project_target_id);
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                ("planning_schema_version", str(SCHEMA_VERSION)),
            )
            existing = {
                row[1]
                for row in connection.execute(
                    "PRAGMA table_info(target_imaging_profiles)"
                )
            }
            for column, column_type in (
                ("nb_proportion", "TEXT"),
                ("ha_share", "TEXT"),
                ("hdr_notes", "TEXT"),
            ):
                if column not in existing:
                    connection.execute(
                        f"ALTER TABLE target_imaging_profiles ADD COLUMN {column} {column_type}"
                    )

    # ------------------------------------------------------------------
    # Session-candidate flags
    # ------------------------------------------------------------------

    def set_session_candidate(self, object_name: str, candidate: bool) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO target_flags (object_name, session_candidate, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(object_name) DO UPDATE SET
                    session_candidate = excluded.session_candidate,
                    updated_at = excluded.updated_at
                """,
                (object_name, 1 if candidate else 0, _now()),
            )

    def is_session_candidate(self, object_name: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT session_candidate FROM target_flags WHERE object_name = ?",
                (object_name,),
            ).fetchone()
        return bool(row and row["session_candidate"])

    def get_session_candidates(self) -> set[str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT object_name FROM target_flags WHERE session_candidate = 1"
            ).fetchall()
        return {row["object_name"] for row in rows}

    def clear_session_candidates(self) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                "UPDATE target_flags SET session_candidate = 0, updated_at = ? "
                "WHERE session_candidate = 1",
                (_now(),),
            )
        return cursor.rowcount

    # ------------------------------------------------------------------
    # Imaging profiles
    # ------------------------------------------------------------------

    def replace_profiles(self, profiles: Iterable[ImagingProfile]) -> int:
        profiles = list(profiles)
        with self._connect() as connection:
            connection.execute("DELETE FROM target_imaging_profiles")
            connection.executemany(
                """
                INSERT INTO target_imaging_profiles (
                    object_name, catalog, display_name, rating, nb_filters,
                    nb_proportion, ha_share, hdr_notes,
                    nb_frame_seconds, nb_integration_hours, nb_ha_oiii_hours,
                    nb_sii_oiii_hours, rgb_frame_seconds, rgb_phase_minutes,
                    total_hours, rationale, session_notes, source_file, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        profile.object_name,
                        profile.catalog,
                        profile.display_name,
                        profile.rating,
                        profile.nb_filters,
                        profile.nb_proportion,
                        profile.ha_share,
                        profile.hdr_notes,
                        profile.nb_frame_seconds,
                        profile.nb_integration_hours,
                        profile.nb_ha_oiii_hours,
                        profile.nb_sii_oiii_hours,
                        profile.rgb_frame_seconds,
                        profile.rgb_phase_minutes,
                        profile.total_hours,
                        profile.rationale,
                        profile.session_notes,
                        profile.source_file,
                        profile.imported_at,
                    )
                    for profile in profiles
                ],
            )
        return len(profiles)

    def get_profile(self, object_name: str) -> Optional[ImagingProfile]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM target_imaging_profiles WHERE object_name = ?",
                (object_name,),
            ).fetchone()
        return self._row_to_profile(row) if row else None

    def get_effective_profile(self, object_name: str) -> Optional[ImagingProfile]:
        """Workbook strategy first, then a derived strategy."""
        profile = self.get_profile(object_name)
        if profile is not None:
            return profile
        return self.get_derived_strategy(object_name)

    def save_derived_strategy(self, profile: ImagingProfile) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO derived_strategies (
                    object_name, catalog, display_name, rating, nb_filters,
                    nb_proportion, ha_share, hdr_notes, nb_frame_seconds,
                    nb_integration_hours, nb_ha_oiii_hours, nb_sii_oiii_hours,
                    rgb_frame_seconds, rgb_phase_minutes, total_hours,
                    rationale, session_notes, source_file, confidence,
                    algorithm_version, explanation, inputs_json, derived_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(object_name) DO UPDATE SET
                    catalog = excluded.catalog,
                    display_name = excluded.display_name,
                    rating = excluded.rating,
                    nb_filters = excluded.nb_filters,
                    nb_proportion = excluded.nb_proportion,
                    ha_share = excluded.ha_share,
                    hdr_notes = excluded.hdr_notes,
                    nb_frame_seconds = excluded.nb_frame_seconds,
                    nb_integration_hours = excluded.nb_integration_hours,
                    nb_ha_oiii_hours = excluded.nb_ha_oiii_hours,
                    nb_sii_oiii_hours = excluded.nb_sii_oiii_hours,
                    rgb_frame_seconds = excluded.rgb_frame_seconds,
                    rgb_phase_minutes = excluded.rgb_phase_minutes,
                    total_hours = excluded.total_hours,
                    rationale = excluded.rationale,
                    session_notes = excluded.session_notes,
                    source_file = excluded.source_file,
                    confidence = excluded.confidence,
                    algorithm_version = excluded.algorithm_version,
                    explanation = excluded.explanation,
                    inputs_json = excluded.inputs_json,
                    derived_at = excluded.derived_at
                """,
                (
                    profile.object_name,
                    profile.catalog,
                    profile.display_name,
                    profile.rating,
                    profile.nb_filters,
                    profile.nb_proportion,
                    profile.ha_share,
                    profile.hdr_notes,
                    profile.nb_frame_seconds,
                    profile.nb_integration_hours,
                    profile.nb_ha_oiii_hours,
                    profile.nb_sii_oiii_hours,
                    profile.rgb_frame_seconds,
                    profile.rgb_phase_minutes,
                    profile.total_hours,
                    profile.rationale,
                    profile.session_notes,
                    profile.source_file,
                    profile.confidence,
                    profile.algorithm_version,
                    profile.explanation,
                    profile.inputs_json,
                    profile.derived_at,
                ),
            )

    def get_derived_strategy(self, object_name: str) -> Optional[ImagingProfile]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM derived_strategies WHERE object_name = ?",
                (object_name,),
            ).fetchone()
        if row is None:
            return None
        profile = self._row_to_profile(row)
        if (profile.source_file or "").startswith("region:"):
            profile.origin = "region"
        else:
            profile.origin = "derived"
        profile.confidence = row["confidence"] or 0.0
        profile.algorithm_version = row["algorithm_version"] or ""
        profile.explanation = row["explanation"] or ""
        profile.inputs_json = row["inputs_json"] or ""
        profile.derived_at = row["derived_at"] or ""
        return profile

    def get_derived_strategies(self) -> list[ImagingProfile]:
        with self._connect() as connection:
            rows = connection.execute("SELECT object_name FROM derived_strategies").fetchall()
        return [
            profile
            for row in rows
            if (profile := self.get_derived_strategy(row["object_name"])) is not None
        ]

    def delete_derived_strategy(self, object_name: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM derived_strategies WHERE object_name = ?", (object_name,)
            )
        return cursor.rowcount > 0

    def get_profiles(self) -> Dict[str, ImagingProfile]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM target_imaging_profiles"
            ).fetchall()
        return {row["object_name"]: self._row_to_profile(row) for row in rows}

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> ImagingProfile:
        keys = row.keys()
        return ImagingProfile(
            object_name=row["object_name"],
            catalog=row["catalog"] or "",
            display_name=row["display_name"] or "",
            rating=row["rating"],
            nb_filters=row["nb_filters"] or "",
            nb_proportion=row["nb_proportion"] or "",
            ha_share=row["ha_share"] or "",
            hdr_notes=row["hdr_notes"] or "",
            nb_frame_seconds=row["nb_frame_seconds"],
            nb_integration_hours=row["nb_integration_hours"],
            nb_ha_oiii_hours=row["nb_ha_oiii_hours"],
            nb_sii_oiii_hours=row["nb_sii_oiii_hours"],
            rgb_frame_seconds=row["rgb_frame_seconds"],
            rgb_phase_minutes=row["rgb_phase_minutes"],
            total_hours=row["total_hours"],
            rationale=row["rationale"] or "",
            session_notes=row["session_notes"] or "",
            source_file=row["source_file"] or "",
            imported_at=row["imported_at"] if "imported_at" in keys else "",
        )

    # ------------------------------------------------------------------
    # Scheduling projects
    # ------------------------------------------------------------------

    def create_project(self, project: SchedulingProject) -> int:
        self._validate_project(project)
        with self._connect() as connection:
            try:
                cursor = connection.execute(
                    """
                    INSERT INTO scheduling_projects (
                        name, period_start, period_end, priority, state,
                        latitude, longitude, gmt_offset, horizon_path,
                        twilight_altitude, min_altitude, slot_minutes,
                        moon_index_limit, notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        project.name.strip(),
                        _date_str(project.period_start),
                        _date_str(project.period_end),
                        project.priority,
                        project.state,
                        project.latitude,
                        project.longitude,
                        project.gmt_offset,
                        project.horizon_path,
                        project.twilight_altitude,
                        project.min_altitude,
                        project.slot_minutes,
                        project.moon_index_limit,
                        project.notes,
                        _now(),
                        _now(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"a project named {project.name!r} already exists") from exc
            project_id = cursor.lastrowid
            for target in project.targets:
                self._insert_target(connection, project_id, target)
        return project_id

    def update_project(self, project: SchedulingProject) -> None:
        if project.id is None:
            raise ValueError("project id is required for update")
        self._validate_project(project)
        with self._connect() as connection:
            cursor = connection.execute(
                """
                UPDATE scheduling_projects SET
                    name = ?, period_start = ?, period_end = ?, priority = ?,
                    state = ?, latitude = ?, longitude = ?, gmt_offset = ?,
                    horizon_path = ?, twilight_altitude = ?, min_altitude = ?,
                    slot_minutes = ?, moon_index_limit = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    project.name.strip(),
                    _date_str(project.period_start),
                    _date_str(project.period_end),
                    project.priority,
                    project.state,
                    project.latitude,
                    project.longitude,
                    project.gmt_offset,
                    project.horizon_path,
                    project.twilight_altitude,
                    project.min_altitude,
                    project.slot_minutes,
                    project.moon_index_limit,
                    project.notes,
                    _now(),
                    project.id,
                ),
            )
            if cursor.rowcount == 0:
                raise KeyError(f"project {project.id} not found")

    def delete_project(self, project_id: int) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM scheduling_projects WHERE id = ?", (project_id,)
            )
        return cursor.rowcount > 0

    def list_projects(self) -> List[ProjectSummary]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT p.*, (
                    SELECT COUNT(*) FROM project_targets t WHERE t.project_id = p.id
                ) AS target_count
                FROM scheduling_projects p
                ORDER BY p.period_start DESC, p.name
                """
            ).fetchall()
        return [
            ProjectSummary(
                id=row["id"],
                name=row["name"],
                period_start=_as_date(row["period_start"]),
                period_end=_as_date(row["period_end"]),
                priority=row["priority"],
                state=row["state"],
                target_count=row["target_count"],
            )
            for row in rows
        ]

    def get_project(self, project_id: int) -> Optional[SchedulingProject]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM scheduling_projects WHERE id = ?", (project_id,)
            ).fetchone()
            if row is None:
                return None
            project = self._row_to_project(row)
            target_rows = connection.execute(
                "SELECT * FROM project_targets WHERE project_id = ? ORDER BY seq, id",
                (project_id,),
            ).fetchall()
            phase_rows = connection.execute(
                """
                SELECT ph.* FROM project_target_phases ph
                JOIN project_targets t ON t.id = ph.project_target_id
                WHERE t.project_id = ?
                ORDER BY ph.phase
                """,
                (project_id,),
            ).fetchall()
        phases_by_target: Dict[int, Dict[str, PhaseBudget]] = {}
        for phase_row in phase_rows:
            phases_by_target.setdefault(phase_row["project_target_id"], {})[
                phase_row["phase"]
            ] = PhaseBudget(
                phase=phase_row["phase"],
                minutes=phase_row["minutes"],
                frame_seconds=phase_row["frame_seconds"],
            )
        for target_row in target_rows:
            project.targets.append(
                ProjectTarget(
                    id=target_row["id"],
                    project_id=project_id,
                    object_name=target_row["object_name"],
                    seq=target_row["seq"],
                    notes=target_row["notes"] or "",
                    phases=phases_by_target.get(target_row["id"], {}),
                )
            )
        return project

    @staticmethod
    def _validate_project(project: SchedulingProject) -> None:
        if not project.name.strip():
            raise ValueError("project name is required")
        if _as_date(project.period_end) < _as_date(project.period_start):
            raise ValueError("project end date must not be before its start date")
        if project.slot_minutes < 5:
            raise ValueError("slot duration must be at least 5 minutes")

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> SchedulingProject:
        return SchedulingProject(
            id=row["id"],
            name=row["name"],
            period_start=_as_date(row["period_start"]),
            period_end=_as_date(row["period_end"]),
            priority=row["priority"],
            state=row["state"],
            latitude=row["latitude"],
            longitude=row["longitude"],
            gmt_offset=row["gmt_offset"],
            horizon_path=row["horizon_path"],
            twilight_altitude=row["twilight_altitude"],
            min_altitude=row["min_altitude"],
            slot_minutes=row["slot_minutes"],
            moon_index_limit=row["moon_index_limit"],
            notes=row["notes"] or "",
        )

    # ------------------------------------------------------------------
    # Project targets and phase budgets
    # ------------------------------------------------------------------

    def add_target(
        self,
        project_id: int,
        object_name: str,
        phases: Optional[Iterable[PhaseBudget]] = None,
        notes: str = "",
    ) -> int:
        if isinstance(phases, Mapping):
            phases = phases.values()
        with self._connect() as connection:
            cursor = connection.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 FROM project_targets WHERE project_id = ?",
                (project_id,),
            )
            seq = cursor.fetchone()[0]
            try:
                cursor = connection.execute(
                    "INSERT INTO project_targets (project_id, object_name, seq, notes) "
                    "VALUES (?, ?, ?, ?)",
                    (project_id, object_name, seq, notes),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    f"{object_name!r} is already in this project"
                ) from exc
            target_id = cursor.lastrowid
            for phase in phases or ():
                self._upsert_phase(connection, target_id, phase)
        return target_id

    def remove_target(self, project_id: int, object_name: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM project_targets WHERE project_id = ? AND object_name = ?",
                (project_id, object_name),
            )
        return cursor.rowcount > 0

    def reorder_targets(self, project_id: int, ordered_names: Sequence[str]) -> None:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT object_name FROM project_targets WHERE project_id = ?",
                (project_id,),
            ).fetchall()
            existing = {row["object_name"] for row in rows}
            if set(ordered_names) != existing:
                raise ValueError("ordered names must match the project's targets")
            for seq, object_name in enumerate(ordered_names, start=1):
                connection.execute(
                    "UPDATE project_targets SET seq = ? "
                    "WHERE project_id = ? AND object_name = ?",
                    (seq, project_id, object_name),
                )

    def set_phase_budget(
        self,
        project_target_id: int,
        phase: str,
        minutes: float,
        frame_seconds: int,
    ) -> None:
        with self._connect() as connection:
            if minutes <= 0:
                connection.execute(
                    "DELETE FROM project_target_phases "
                    "WHERE project_target_id = ? AND phase = ?",
                    (project_target_id, phase),
                )
                return
            self._upsert_phase(
                connection,
                project_target_id,
                PhaseBudget(phase=phase, minutes=float(minutes), frame_seconds=int(frame_seconds)),
            )

    def set_target_phases(
        self, project_target_id: int, phases: Iterable[PhaseBudget]
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM project_target_phases WHERE project_target_id = ?",
                (project_target_id,),
            )
            for phase in phases:
                if phase.minutes > 0:
                    self._upsert_phase(connection, project_target_id, phase)

    @staticmethod
    def _insert_target(
        connection: sqlite3.Connection, project_id: int, target: ProjectTarget
    ) -> None:
        cursor = connection.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM project_targets WHERE project_id = ?",
            (project_id,),
        )
        seq = target.seq or cursor.fetchone()[0]
        cursor = connection.execute(
            "INSERT INTO project_targets (project_id, object_name, seq, notes) "
            "VALUES (?, ?, ?, ?)",
            (project_id, target.object_name, seq, target.notes),
        )
        target_id = cursor.lastrowid
        for phase in target.phases.values():
            PlanningRepository._upsert_phase(connection, target_id, phase)

    @staticmethod
    def _upsert_phase(
        connection: sqlite3.Connection, target_id: int, phase: PhaseBudget
    ) -> None:
        connection.execute(
            """
            INSERT INTO project_target_phases (project_target_id, phase, minutes, frame_seconds)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(project_target_id, phase) DO UPDATE SET
                minutes = excluded.minutes,
                frame_seconds = excluded.frame_seconds
            """,
            (target_id, phase.phase, phase.minutes, phase.frame_seconds),
        )
