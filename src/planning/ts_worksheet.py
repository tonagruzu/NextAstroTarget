"""Target Scheduler hand-off worksheet.

The worksheet mirrors the plugin's manual-entry fields; it never writes to the
plugin or to NINA.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from src.planning.forecast import TargetInfo
from src.planning.models import PhaseBudget, SchedulingProject

STATE_NAMES = {0: "Draft", 1: "Active", 2: "Inactive", 3: "Closed"}
PRIORITY_NAMES = {0: "Low", 1: "Normal", 2: "High"}


@dataclass(frozen=True)
class WorksheetLine:
    section: str
    target: str
    field: str
    value: str
    detail: str = ""


@dataclass
class TargetSchedulerWorksheet:
    project_name: str
    lines: List[WorksheetLine] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def as_text(self) -> str:
        output: List[str] = []
        current_section = None
        current_target = None
        for line in self.lines:
            if line.section != current_section:
                output.append("")
                output.append(line.section.upper())
                current_section = line.section
                current_target = None
            if line.target and line.target != current_target:
                output.append(f"  {line.target}")
                current_target = line.target
            indent = "    " if line.target else "  "
            detail = f"  [{line.detail}]" if line.detail else ""
            output.append(f"{indent}{line.field}: {line.value}{detail}")
        if self.warnings:
            output.append("")
            output.append("WARNINGS")
            for warning in self.warnings:
                output.append(f"  - {warning}")
        return "\n".join(output).strip() + "\n"

    def as_csv(self) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["Section", "Target", "Field", "Value", "Detail"])
        for line in self.lines:
            writer.writerow([line.section, line.target, line.field, line.value, line.detail])
        return buffer.getvalue()


def format_ra(ra_deg: float) -> str:
    total_seconds = round((ra_deg % 360.0) / 15.0 * 3600.0)
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    hours %= 24
    return f"{hours:02d}h {minutes:02d}m {seconds:02d}s"


def format_dec(dec_deg: float) -> str:
    sign = "-" if dec_deg < 0 else "+"
    total_seconds = round(abs(dec_deg) * 3600.0)
    degrees, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{sign}{degrees:02d}° {minutes:02d}′ {seconds:02d}″"


def twilight_level(twilight_altitude: float) -> Tuple[int, str]:
    if twilight_altitude <= -15:
        return 0, "Nighttime (-18°)"
    if twilight_altitude <= -9:
        return 1, "Astronomical (-12°)"
    if twilight_altitude <= -3:
        return 2, "Nautical (-6°)"
    return 3, "Civil (0°)"


def _total_minutes(phases: Mapping[str, PhaseBudget]) -> float:
    return sum(phase.minutes for phase in phases.values())


def build_worksheet(
    project: SchedulingProject,
    targets: Mapping[str, TargetInfo],
    filter_map: Mapping[str, str],
    profiles: Optional[Mapping[str, object]] = None,
) -> TargetSchedulerWorksheet:
    """Build the worksheet model from a saved project."""
    profiles = profiles or {}
    worksheet = TargetSchedulerWorksheet(project_name=project.name)
    level, level_name = twilight_level(project.twilight_altitude)

    def line(section, target, field_name, value, detail=""):
        worksheet.lines.append(
            WorksheetLine(section, target, field_name, str(value), detail)
        )

    line("Assumptions", "", "Latitude", f"{project.latitude:.5f}")
    line("Assumptions", "", "Longitude", f"{project.longitude:.5f}")
    line("Assumptions", "", "Horizon file", project.horizon_path or "(none)")
    line("Assumptions", "", "Twilight", f"{project.twilight_altitude:g}° ({level_name})")
    line("Assumptions", "", "Slot duration", f"{project.slot_minutes} min")
    line("Assumptions", "", "Project period", f"{project.period_start} to {project.period_end}")
    line(
        "Assumptions",
        "",
        "Execution",
        "A night timeline is a forecast; Target Scheduler chooses the runtime order.",
    )

    line("Project", "", "Name", project.name)
    line("Project", "", "State", STATE_NAMES.get(project.state, str(project.state)))
    line("Project", "", "Priority", PRIORITY_NAMES.get(project.priority, str(project.priority)))
    line("Project", "", "Minimum Time", f"{project.slot_minutes}")
    line("Project", "", "Minimum Altitude", f"{project.min_altitude:g}")
    line("Project", "", "Maximum Altitude", "0")
    line("Project", "", "Use Custom Horizon", "Yes" if project.horizon_path else "No")
    line("Project", "", "Horizon Offset", "0")
    line("Project", "", "Meridian Window", "0")
    line("Project", "", "Filter Switch Frequency", "0")
    line("Project", "", "Dither Every", "0")
    line("Project", "", "Enable Grader", "Yes")
    line("Project", "", "Active Period", f"{project.period_start} to {project.period_end}")

    template_rows: Dict[str, Tuple[str, int]] = {}

    for target in project.targets:
        info = targets.get(target.object_name)
        if info is None:
            worksheet.warnings.append(
                f"{target.object_name}: not in the catalogue; target not included"
            )
            continue
        line("Targets", target.object_name, "Name", target.object_name)
        line("Targets", target.object_name, "RA", format_ra(info.ra_deg))
        line("Targets", target.object_name, "Dec", format_dec(info.dec_deg))
        line("Targets", target.object_name, "Rotation", "0")
        line("Targets", target.object_name, "ROI", "100")
        line("Targets", target.object_name, "Active", "Yes")
        line(
            "Targets",
            target.object_name,
            "Total budget",
            f"{_total_minutes(target.phases) / 60.0:.2f} h",
        )

        profile = profiles.get(target.object_name)
        if profile is not None:
            line("Targets", target.object_name, "Filters", profile.nb_filters or "—")
            ha = profile.nb_ha_oiii_hours
            sii = profile.nb_sii_oiii_hours
            if ha or sii:
                total = (ha or 0) + (sii or 0)
                split = " / ".join(
                    part
                    for part in (
                        f"Ha {ha:g}h ({ha / total:.0%})" if ha else "",
                        f"SII {sii:g}h ({sii / total:.0%})" if sii else "",
                    )
                    if part
                )
            elif profile.nb_proportion:
                split = profile.nb_proportion
            elif profile.ha_share:
                split = f"Ha share {profile.ha_share}"
            elif profile.nb_integration_hours:
                split = f"NB total {profile.nb_integration_hours:g}h (50/50 default)"
            else:
                split = "—"
            line("Targets", target.object_name, "NB split", split)
            line(
                "Targets",
                target.object_name,
                "RGB (stars)",
                (
                    f"{profile.rgb_phase_minutes} min @ {profile.rgb_frame_seconds}s"
                    if profile.rgb_phase_minutes and profile.rgb_frame_seconds
                    else (
                        f"{profile.rgb_phase_minutes} min"
                        if profile.rgb_phase_minutes
                        else "—"
                    )
                ),
            )
            line("Targets", target.object_name, "HDR", profile.hdr_notes or "—")
            line(
                "Targets",
                target.object_name,
                "Frame lengths",
                f"NB {profile.nb_frame_seconds or '—'}s / RGB {profile.rgb_frame_seconds or '—'}s",
            )
            line(
                "Targets",
                target.object_name,
                "Strategy source",
                (
                    f"derived ({profile.confidence:.0%})"
                    if profile.origin == "derived"
                    else (
                        f"region ({profile.source_file.replace('region:', '')})"
                        if profile.origin == "region"
                        else "workbook"
                    )
                ),
            )

        if not target.phases:
            worksheet.warnings.append(
                f"{target.object_name}: no phase budget; no exposure plan suggested"
            )
            continue

        for phase in target.phases.values():
            filter_name = filter_map.get(phase.phase, "")
            frames = phase.frames()
            if frames < 1:
                worksheet.warnings.append(
                    f"{target.object_name}: {phase.phase} budget is shorter than one frame"
                )
                continue
            if not filter_name:
                worksheet.warnings.append(
                    f"{target.object_name}: {phase.phase} is not mapped to a filter name"
                )
                filter_name = "(unmapped)"
            template_name = phase.phase
            line(
                "Exposure plans",
                target.object_name,
                template_name,
                f"{phase.frame_seconds} s × {frames}",
                f"Filter {filter_name}; budget {phase.minutes:.0f} min",
            )
            template_rows.setdefault(
                template_name, (filter_name, phase.frame_seconds)
            )

    for template_name, (filter_name, frame_seconds) in sorted(template_rows.items()):
        line("Exposure templates", "", "Name", template_name)
        line("Exposure templates", "", "Filter", filter_name)
        line("Exposure templates", "", "Default Exposure", f"{frame_seconds}")
        line("Exposure templates", "", "Gain", "-1")
        line("Exposure templates", "", "Offset", "-1")
        line("Exposure templates", "", "Bin", "1")
        line("Exposure templates", "", "Readout", "-1")
        line("Exposure templates", "", "Twilight Level", f"{level} ({level_name})")
        line("Exposure templates", "", "Minutes Offset", "0")
        line("Exposure templates", "", "Moon Avoidance", "Off")

    return worksheet
