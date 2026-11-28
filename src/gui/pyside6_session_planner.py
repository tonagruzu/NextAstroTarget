"""Scheduling Projects screen: projects, target budgets, forecast and worksheet."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.database.database_manager import DatabaseManager
from src.database.planning_repository import PlanningRepository
from src.horizon.horizon_profile import HorizonProfile
from src.horizon.horizon_loader import load_configured_horizon
from src.planning.forecast import TargetInfo, forecast_night
from src.planning.catalogue import load_catalogue as load_catalogue_objects
from src.planning.enrichment import CatalogueEnricher
from src.planning.imaging_settings import ImagingSettings
from src.planning.strategy_derivation import (
    derive_strategy,
    find_region_components,
    find_region_profile,
)
from src.planning.models import PHASE_LABELS, PhaseBudget, ProjectTarget, SchedulingProject
from src.planning.profile_importer import default_phase_budgets
from src.planning.settings import PlanningSettings
from src.planning.ts_worksheet import build_worksheet
from src.paths import data_dir

STATE_NAMES = ["Draft", "Active", "Inactive", "Closed"]
PRIORITY_NAMES = ["Low", "Normal", "High"]


class BudgetDialog(QDialog):
    """Edit the per-phase exposure budget for one target."""

    def __init__(self, target: ProjectTarget, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Exposure budgets — {target.object_name}")
        self.resize(680, 420)
        layout = QVBoxLayout(self)

        intro = QLabel(
            "Plan how much integration time to give each filter. "
            "Enter hours for the filter phases and the frame length used for each sub-exposure. "
            "RGB/UV-IR is always useful for star colours; narrowband phases are for the nebula. "
            "Set a phase to 0 h to omit it."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(
            ["Filter phase", "Integration (hours)", "Frame length (s)", "Frames"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setRowCount(len(PHASE_LABELS))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.Fixed
            )
            self.table.setColumnWidth(column, 130)
        self.table.setMinimumHeight(190)
        self.rows = {}
        self.frame_items = {}
        for row, phase in enumerate(PHASE_LABELS):
            budget = target.phases.get(phase)
            hours = QDoubleSpinBox()
            hours.setRange(0, 200)
            hours.setDecimals(2)
            hours.setSingleStep(0.5)
            hours.setSuffix(" h")
            hours.setMinimumHeight(30)
            hours.setValue((budget.minutes / 60.0) if budget else 0.0)

            frame = QSpinBox()
            frame.setRange(1, 3600)
            frame.setSingleStep(10)
            frame.setSuffix(" s")
            frame.setMinimumHeight(30)
            default_frame = 30 if phase == "UV/IR" else 180
            frame.setValue(budget.frame_seconds if budget else default_frame)

            phase_item = QTableWidgetItem(
                {
                    "NB Ha/OIII": "NB Ha/OIII (nebulae)",
                    "NB SII/OIII": "NB SII/OIII (nebulae)",
                    "UV/IR": "UV/IR (stars, RGB)",
                }.get(phase, phase)
            )
            self.table.setItem(row, 0, phase_item)
            self.table.setCellWidget(row, 1, hours)
            self.table.setCellWidget(row, 2, frame)
            frames_item = QTableWidgetItem("0")
            frames_item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 3, frames_item)
            self.table.setRowHeight(row, 42)

            hours.valueChanged.connect(self._update_summary)
            frame.valueChanged.connect(self._update_summary)
            self.rows[phase] = (hours, frame)
            self.frame_items[phase] = frames_item
        layout.addWidget(self.table)

        self.summary = QLabel()
        self.summary.setStyleSheet("color: #4A9EFF; font-weight: bold;")
        layout.addWidget(self.summary)
        self._update_summary()

        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel | QDialogButtonBox.Reset
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.Reset).clicked.connect(self._reset)
        layout.addWidget(buttons)

    def _update_summary(self):
        total = 0.0
        for phase, (hours, frame) in self.rows.items():
            frames = int(hours.value() * 3600 // max(1, frame.value()))
            self.frame_items[phase].setText(str(frames) if hours.value() > 0 else "—")
            total += hours.value()
        rgb = self.rows["UV/IR"][0].value()
        nb = total - rgb
        self.summary.setText(
            f"Total planned integration: {total:.2f} h  "
            f"(narrowband {nb:.2f} h, RGB/UV-IR {rgb * 60:.0f} min)"
        )

    def _reset(self):
        for phase, (hours, frame) in self.rows.items():
            hours.setValue(0.0)
            frame.setValue(30 if phase == "UV/IR" else 180)
        self._update_summary()

    def phases(self) -> List[PhaseBudget]:
        result = []
        for phase, (hours, frame) in self.rows.items():
            if hours.value() > 0:
                result.append(
                    PhaseBudget(phase, hours.value() * 60.0, frame.value())
                )
        return result


class WorksheetDialog(QDialog):
    """Display, copy and export the Target Scheduler worksheet."""

    def __init__(self, worksheet, parent=None):
        super().__init__(parent)
        self.worksheet = worksheet
        self.setWindowTitle("Target Scheduler worksheet")
        self.resize(900, 700)
        layout = QVBoxLayout(self)
        info = QLabel(
            "Enter these values in the Target Scheduler GUI. "
            "A night timeline is a forecast; Target Scheduler chooses the runtime order."
        )
        info.setWordWrap(True)
        layout.addWidget(info)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlainText(worksheet.as_text())
        font = self.text.font()
        font.setFamily("Consolas")
        self.text.setFont(font)
        layout.addWidget(self.text)
        buttons = QHBoxLayout()
        copy_btn = QPushButton("Copy")
        copy_btn.clicked.connect(self.copy)
        csv_btn = QPushButton("Export CSV…")
        csv_btn.clicked.connect(self.export_csv)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(copy_btn)
        buttons.addWidget(csv_btn)
        buttons.addStretch()
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    def copy(self):
        QApplication.clipboard().setText(self.worksheet.as_text())
        QMessageBox.information(self, "Copied", "Worksheet copied to the clipboard.")

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export worksheet", f"{self.worksheet.project_name}.csv", "CSV (*.csv)"
        )
        if not path:
            return
        destination = Path(path)
        temp = destination.with_suffix(destination.suffix + ".tmp")
        try:
            temp.write_text(self.worksheet.as_csv(), encoding="utf-8-sig")
            temp.replace(destination)
        except OSError as exc:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Exported", f"Saved to {destination}")


class SessionPlannerScreen(QWidget):
    """Manage scheduling projects and forecast a night."""

    back_requested = Signal()

    def __init__(
        self,
        parent,
        db_manager: DatabaseManager,
        observatory: Dict,
        observation_datetime: Optional[datetime] = None,
        horizon_profile: Optional[HorizonProfile] = None,
        planning_settings: Optional[PlanningSettings] = None,
    ):
        super().__init__(parent)
        self.db_manager = db_manager
        self.observatory = observatory
        self.observation_datetime = observation_datetime or datetime.now()
        self.logger = logging.getLogger(__name__)
        self.repo = PlanningRepository(db_manager.db_path)
        self.repo.ensure_schema()
        self.planning_settings = planning_settings or PlanningSettings.load(
            get_setting=db_manager.get_setting
        )
        self.imaging_settings = ImagingSettings.load(
            get_setting=db_manager.get_setting
        )
        self._enricher: Optional[CatalogueEnricher] = None
        self.catalogue_objects = load_catalogue_objects(db_manager.db_path)
        self._refresh_profiles_if_needed()
        if horizon_profile is None:
            horizon_profile = load_configured_horizon(self.planning_settings).profile
        self.horizon_profile = horizon_profile
        self.current_project: Optional[SchedulingProject] = None
        self.catalog = self._load_catalogue()
        self._build_ui()
        self.refresh_projects()
        self._select_default_project()

    def _refresh_profiles_if_needed(self):
        """Re-import profiles created before proportion parsing existed."""
        path = self.planning_settings.profile_workbook
        if path is None or not Path(path).exists():
            return
        profiles = self.repo.get_profiles()
        if not profiles:
            return
        if not any(
            not profile.nb_proportion and profile.nb_ha_oiii_hours is None
            for profile in profiles.values()
        ):
            return
        try:
            from src.planning.profile_importer import import_profiles

            summary = import_profiles(
                path, self.db_manager.db_path, repository=self.repo
            )
            self.logger.info(
                "Refreshed strategy profiles with proportions: %s", summary
            )
        except Exception as exc:
            self.logger.warning("Could not refresh strategy profiles: %s", exc)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)

        header = QHBoxLayout()
        title = QLabel("Scheduling Projects")
        title.setStyleSheet("color: #4A9EFF; font-size: 18pt; font-weight: bold;")
        header.addWidget(title)
        header.addStretch()
        back = QPushButton("← Back to targets")
        back.clicked.connect(self.back_requested.emit)
        header.addWidget(back)
        import_btn = QPushButton("Import strategy…")
        import_btn.clicked.connect(self.import_strategy)
        header.addWidget(import_btn)
        root.addLayout(header)

        splitter = QHBoxLayout()
        root.addLayout(splitter, 1)

        left = QVBoxLayout()
        left.setContentsMargins(8, 8, 8, 8)
        self.project_list = QListWidget()
        self.project_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.project_list.setTextElideMode(Qt.ElideRight)
        self.project_list.currentItemChanged.connect(self._on_project_selected)
        left.addWidget(self.project_list, 1)
        row = QHBoxLayout()
        new_btn = QPushButton("New")
        new_btn.clicked.connect(self.new_project)
        delete_btn = QPushButton("Delete")
        delete_btn.clicked.connect(self.delete_project)
        row.addWidget(new_btn)
        row.addWidget(delete_btn)
        left.addLayout(row)
        projects_box = QGroupBox("Projects")
        projects_box.setLayout(left)
        projects_box.setMinimumWidth(340)
        projects_box.setMaximumWidth(460)
        splitter.addWidget(projects_box)

        right = QVBoxLayout()
        right.setContentsMargins(6, 0, 6, 0)
        splitter.addLayout(right, 1)

        form_box = QGroupBox("Project details")
        form_box.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)
        form = QGridLayout(form_box)
        form.setVerticalSpacing(5)
        form.setHorizontalSpacing(10)
        form.setContentsMargins(10, 8, 10, 8)

        self.name_edit = QLineEdit()
        self.name_edit.setMaximumWidth(220)
        form.addWidget(QLabel("Name"), 0, 0)
        form.addWidget(self.name_edit, 0, 1, 1, 2)

        dates = QHBoxLayout()
        dates.setSpacing(6)
        self.start_edit = QDateEdit(calendarPopup=True)
        self.start_edit.setDisplayFormat("yyyy-MM-dd")
        self.start_edit.setMaximumWidth(115)
        self.end_edit = QDateEdit(calendarPopup=True)
        self.end_edit.setDisplayFormat("yyyy-MM-dd")
        self.end_edit.setMaximumWidth(115)
        dates.addWidget(self.start_edit)
        dates.addWidget(QLabel("to"))
        dates.addWidget(self.end_edit)
        dates.addStretch()
        dates_widget = QWidget()
        dates_widget.setLayout(dates)
        form.addWidget(QLabel("Period"), 0, 3)
        form.addWidget(dates_widget, 0, 4, 1, 2)

        self.priority_combo = QComboBox()
        self.priority_combo.addItems(PRIORITY_NAMES)
        self.priority_combo.setMaximumWidth(120)
        self.state_combo = QComboBox()
        self.state_combo.addItems(STATE_NAMES)
        self.state_combo.setMaximumWidth(120)
        form.addWidget(QLabel("Priority"), 1, 0)
        form.addWidget(self.priority_combo, 1, 1)
        form.addWidget(QLabel("State"), 1, 2)
        form.addWidget(self.state_combo, 1, 3)

        self.slot_spin = QSpinBox()
        self.slot_spin.setRange(5, 600)
        self.slot_spin.setSuffix(" min")
        self.slot_spin.setMaximumWidth(100)
        self.slot_spin.setToolTip(
            "Minimum continuous window above the horizon required to consider a target."
        )
        form.addWidget(QLabel("Window"), 1, 4)
        form.addWidget(self.slot_spin, 1, 5)

        self.twilight_spin = QDoubleSpinBox()
        self.twilight_spin.setRange(-30, 0)
        self.twilight_spin.setDecimals(0)
        self.twilight_spin.setSuffix("°")
        self.twilight_spin.setMaximumWidth(100)
        form.addWidget(QLabel("Twilight"), 2, 0)
        form.addWidget(self.twilight_spin, 2, 1)

        self.min_alt_spin = QDoubleSpinBox()
        self.min_alt_spin.setRange(0, 89)
        self.min_alt_spin.setDecimals(1)
        self.min_alt_spin.setSuffix("°")
        self.min_alt_spin.setMaximumWidth(100)
        self.min_alt_spin.setToolTip(
            "Targets must rise at least this high for the window to count."
        )
        form.addWidget(QLabel("Altitude"), 2, 2)
        form.addWidget(self.min_alt_spin, 2, 3)

        self.moon_spin = QDoubleSpinBox()
        self.moon_spin.setRange(0, 100)
        self.moon_spin.setDecimals(0)
        self.moon_spin.setMaximumWidth(100)
        self.moon_spin.setToolTip(
            "Maximum moon index (0–100); 0 disables the moon limit."
        )
        form.addWidget(QLabel("Moon"), 2, 4)
        form.addWidget(self.moon_spin, 2, 5)

        self.notes_edit = QLineEdit()
        self.notes_edit.setMaximumWidth(280)
        form.addWidget(QLabel("Notes"), 3, 0)
        form.addWidget(self.notes_edit, 3, 1, 1, 4)

        for widget in (
            self.name_edit,
            self.start_edit,
            self.end_edit,
            self.priority_combo,
            self.state_combo,
            self.slot_spin,
            self.twilight_spin,
            self.min_alt_spin,
            self.moon_spin,
            self.notes_edit,
        ):
            widget.setMinimumHeight(24)
            widget.setMaximumHeight(28)
        dates_widget.setMaximumHeight(28)

        save_btn = QPushButton("Save project")
        save_btn.clicked.connect(self.save_project)
        form.addWidget(save_btn, 3, 5, alignment=Qt.AlignRight)

        form_row = QHBoxLayout()
        form_row.addWidget(form_box)
        form_row.addStretch(1)
        right.addLayout(form_row)

        target_box = QGroupBox("Project targets")
        target_box.setMinimumHeight(220)
        target_layout = QVBoxLayout(target_box)
        self.target_table = QTableWidget()
        self.target_table.setColumnCount(11)
        self.target_table.setHorizontalHeaderLabels(
            [
                "Object",
                "Rating",
                "Recommended filters",
                "Ha/OIII (h)",
                "SII/OIII (h)",
                "UV/IR (min)",
                "HDR",
                "Total (h)",
                "Source",
                "Status",
                "Description / strategy",
            ]
        )
        self.target_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.target_table.setSelectionMode(QTableWidget.SingleSelection)
        self.target_table.verticalHeader().setVisible(False)
        self.target_table.setToolTip(
            "Double-click for strategy details. Right-click for budgets, reordering "
            "and component expansion."
        )
        target_header = self.target_table.horizontalHeader()
        target_header.setStretchLastSection(False)
        target_header.setMinimumSectionSize(55)
        target_header.setSectionResizeMode(0, QHeaderView.Interactive)
        self.target_table.setColumnWidth(0, 180)
        self.target_table.setColumnWidth(1, 55)
        self.target_table.setColumnWidth(2, 170)
        self.target_table.setColumnWidth(3, 85)
        self.target_table.setColumnWidth(4, 85)
        self.target_table.setColumnWidth(5, 90)
        self.target_table.setColumnWidth(6, 140)
        self.target_table.setColumnWidth(7, 75)
        self.target_table.setColumnWidth(8, 95)
        self.target_table.setColumnWidth(9, 90)
        target_header.setSectionResizeMode(10, QHeaderView.Stretch)
        self.target_table.doubleClicked.connect(self.show_target_profile)
        self.target_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.target_table.customContextMenuRequested.connect(
            self._show_target_context_menu
        )
        target_layout.addWidget(self.target_table)
        buttons = QHBoxLayout()
        add_btn = QPushButton("Add marked targets")
        add_btn.clicked.connect(self.add_marked_targets)
        remove_btn = QPushButton("Remove")
        remove_btn.clicked.connect(self.remove_target)
        budget_btn = QPushButton("Edit budgets")
        budget_btn.clicked.connect(self.edit_budgets)
        recommended_btn = QPushButton("Use recommended budgets")
        recommended_btn.setToolTip(
            "Derive a strategy when no workbook profile exists, then replace the "
            "selected target's budgets (or every target when nothing is selected)."
        )
        recommended_btn.clicked.connect(self.apply_profile_budgets)
        for widget in (add_btn, remove_btn, budget_btn, recommended_btn):
            buttons.addWidget(widget)
        buttons.addStretch()
        self.enrichment_check = QCheckBox("Online enrichment")
        self.enrichment_check.setChecked(self.imaging_settings.enrichment_enabled)
        self.enrichment_check.setToolTip(
            "Fill missing type, size and surface brightness from SIMBAD/NED/HyperLEDA "
            "during strategy derivation. Read-only, cached locally, off by default. "
            "The first lookup per target can take a few seconds."
        )
        self.enrichment_check.toggled.connect(self._on_enrichment_toggled)
        buttons.addWidget(self.enrichment_check)
        target_layout.addLayout(buttons)
        right.addWidget(target_box, 1)

        forecast_box = QGroupBox("Night forecast")
        forecast_box.setMinimumHeight(250)
        forecast_box.setMaximumWidth(1250)
        forecast_layout = QVBoxLayout(forecast_box)
        controls = QHBoxLayout()
        self.forecast_date = QDateEdit(calendarPopup=True)
        self.forecast_date.setDisplayFormat("yyyy-MM-dd")
        forecast_btn = QPushButton("Forecast")
        forecast_btn.clicked.connect(self.run_forecast)
        worksheet_btn = QPushButton("Target Scheduler worksheet")
        worksheet_btn.clicked.connect(self.show_worksheet)
        controls.addWidget(QLabel("Night"))
        controls.addWidget(self.forecast_date)
        controls.addWidget(forecast_btn)
        controls.addStretch()
        controls.addWidget(worksheet_btn)
        forecast_layout.addLayout(controls)

        self.forecast_table = QTableWidget()
        self.forecast_table.setColumnCount(9)
        self.forecast_table.setHorizontalHeaderLabels(
            [
                "Target",
                "Window start",
                "Window end",
                "Window",
                "Ha/OIII",
                "SII/OIII",
                "UV/IR",
                "Alt",
                "Moon idx",
            ]
        )
        self.forecast_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.forecast_table.setSelectionMode(QTableWidget.SingleSelection)
        self.forecast_table.verticalHeader().setVisible(False)
        forecast_header = self.forecast_table.horizontalHeader()
        forecast_header.setStretchLastSection(False)
        forecast_header.setMinimumSectionSize(80)
        forecast_header.setSectionResizeMode(0, QHeaderView.Interactive)
        self.forecast_table.setColumnWidth(0, 180)
        for column in range(1, 9):
            forecast_header.setSectionResizeMode(column, QHeaderView.Interactive)
        # Size the condition columns from the actual header font so labels such
        # as "Window start" and "SII/OIII" are never truncated.
        header_metrics = QFontMetrics(forecast_header.font())
        for column in range(1, 9):
            label = self.forecast_table.horizontalHeaderItem(column).text()
            self.forecast_table.setColumnWidth(
                column, header_metrics.horizontalAdvance(label) + 28
            )
        self.forecast_table.itemSelectionChanged.connect(
            self._update_forecast_details
        )
        forecast_layout.addWidget(self.forecast_table, 1)

        self._forecast_targets = []
        self._forecast_slots = []
        self.unscheduled_label = QLabel("")
        self.unscheduled_label.setWordWrap(True)
        forecast_layout.addWidget(self.unscheduled_label)

        # The strategy panel is deliberately outside the forecast group: the
        # forecast stays compact (the Target column is capped) and the strategy
        # text fills the free space to its right.
        strategy_box = QGroupBox("Target strategy")
        strategy_box.setMinimumWidth(300)
        strategy_layout = QVBoxLayout(strategy_box)
        self.forecast_details = QPlainTextEdit()
        self.forecast_details.setReadOnly(True)
        self.forecast_details.setPlaceholderText(
            "Select a forecast row to see how this target should be imaged: "
            "filters, Ha/SII split, RGB stars, HDR and rationale."
        )
        strategy_layout.addWidget(self.forecast_details)

        forecast_row = QHBoxLayout()
        forecast_row.addWidget(forecast_box, 3)
        forecast_row.addWidget(strategy_box, 1)
        right.addLayout(forecast_row, 1)

    def _fit_forecast_columns(self):
        """Let the Target column use the spare width, capped to stay compact."""
        if not hasattr(self, "forecast_table"):
            return
        fixed = sum(
            self.forecast_table.columnWidth(column) for column in range(1, 9)
        )
        available = self.forecast_table.viewport().width() - fixed
        self.forecast_table.setColumnWidth(0, max(120, min(200, available)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_forecast_columns()

    def showEvent(self, event):
        super().showEvent(event)
        # The first resize event can arrive before the tables receive their
        # final width; recompute once the layout has settled.
        QTimer.singleShot(0, self._fit_forecast_columns)

    # ------------------------------------------------------------------
    # Catalogue and project helpers
    # ------------------------------------------------------------------

    def _load_catalogue(self) -> Dict[str, Dict]:
        import sqlite3

        try:
            with sqlite3.connect(self.db_manager.db_path) as connection:
                rows = connection.execute(
                    """
                    SELECT [Imm Deep Sky Compendium -  2023 - 4th Edition],
                           [Unnamed: 12], [Unnamed: 14], [Unnamed: 9]
                    FROM Main
                    """
                ).fetchall()
        except Exception as exc:
            self.logger.error("Could not load catalogue: %s", exc)
            return {}
        catalog = {}
        for name, ra, dec, rating in rows:
            try:
                rating_value = int(str(rating)[0]) if rating else 0
            except (TypeError, ValueError):
                rating_value = 0
            try:
                catalog[str(name)] = {
                    "ra_deg": float(ra),
                    "dec_deg": float(dec),
                    "rating": rating_value,
                }
            except (TypeError, ValueError):
                continue
        return catalog

    def _select_default_project(self):
        if self.project_list.count():
            self.project_list.setCurrentRow(0)

    def refresh_projects(self):
        current_id = self.current_project.id if self.current_project else None
        self.project_list.blockSignals(True)
        self.project_list.clear()
        summaries = self.repo.list_projects()
        for summary in summaries:
            full_text = (
                f"{summary.name}  ({summary.period_start} → {summary.period_end}, "
                f"{summary.target_count} targets)"
            )
            item = QListWidgetItem(
                f"{summary.name}  ·  {summary.target_count} targets"
            )
            item.setToolTip(full_text)
            item.setData(Qt.UserRole, summary.id)
            self.project_list.addItem(item)
            if current_id == summary.id:
                self.project_list.setCurrentItem(item)
        self.project_list.blockSignals(False)

    def _on_project_selected(self, current, previous=None):
        if current is None:
            return
        project_id = current.data(Qt.UserRole)
        project = self.repo.get_project(project_id)
        if project is None:
            return
        self.current_project = project
        self._load_project_form(project)

    def _load_project_form(self, project: SchedulingProject):
        self.name_edit.setText(project.name)
        self.start_edit.setDate(
            QDate(project.period_start.year, project.period_start.month, project.period_start.day)
        )
        self.end_edit.setDate(
            QDate(project.period_end.year, project.period_end.month, project.period_end.day)
        )
        self.priority_combo.setCurrentIndex(max(0, min(2, project.priority)))
        self.state_combo.setCurrentIndex(max(0, min(3, project.state)))
        self.slot_spin.setValue(project.slot_minutes)
        self.twilight_spin.setValue(project.twilight_altitude)
        self.min_alt_spin.setValue(project.min_altitude)
        self.moon_spin.setValue(project.moon_index_limit)
        self.notes_edit.setText(project.notes)

        forecast_day = self.observation_datetime.date()
        if not (project.period_start <= forecast_day <= project.period_end):
            forecast_day = project.period_start
        self.forecast_date.setDate(
            QDate(forecast_day.year, forecast_day.month, forecast_day.day)
        )
        self._refresh_targets()
        self.forecast_table.setRowCount(0)
        self.unscheduled_label.setText("")
        self._forecast_targets = []
        self._forecast_slots = []
        if hasattr(self, "forecast_details"):
            self.forecast_details.clear()

    def _profile_columns(self, name: str):
        profile = self.repo.get_effective_profile(name)
        if profile is None:
            return (
                (
                    "No profile",
                    "—",
                    "—",
                    "—",
                    "No strategy profile; import the workbook or derive one.",
                    "none",
                ),
                "No strategy profile; import the workbook or derive one.",
            )

        filters = profile.nb_filters or "—"
        ha = profile.nb_ha_oiii_hours
        sii = profile.nb_sii_oiii_hours
        if ha or sii:
            total = (ha or 0) + (sii or 0)
            parts = []
            if ha:
                parts.append(f"Ha {ha:g}h ({ha / total:.0%})")
            if sii:
                parts.append(f"SII {sii:g}h ({sii / total:.0%})")
            split = " / ".join(parts)
        elif profile.nb_proportion:
            split = profile.nb_proportion
        elif profile.ha_share:
            split = f"Ha share {profile.ha_share}"
        elif profile.nb_integration_hours:
            split = f"NB total {profile.nb_integration_hours:g}h (50/50 default)"
        else:
            split = "—"

        rgb = "—"
        if profile.rgb_phase_minutes:
            rgb = f"{profile.rgb_phase_minutes} min"
            if profile.rgb_frame_seconds:
                rgb += f" @ {profile.rgb_frame_seconds}s"

        hdr = profile.hdr_notes or "—"
        description = profile.rationale or profile.session_notes or "—"
        if profile.origin == "derived":
            source = f"derived {profile.confidence:.0%}"
        elif profile.origin == "workbook":
            source = "workbook"
        elif profile.origin == "region":
            component = profile.source_file.replace("region:", "")
            source = f"region {component}"
        else:
            source = profile.origin or "none"

        details = [
            f"Source: {source}",
            f"Recommended filters: {filters}",
            f"NB split: {split}",
            f"NB frame: {profile.nb_frame_seconds or '—'} s",
            f"NB integration: {profile.nb_integration_hours or '—'} h",
            f"UV/IR (stars): {rgb}",
            f"HDR: {hdr}",
            f"Total: {profile.total_hours or '—'} h",
            f"Description: {description}",
        ]
        if profile.explanation:
            details.append(f"Derivation: {profile.explanation}")
        if profile.session_notes:
            details.append(f"Session notes: {profile.session_notes}")
        return (filters, split, rgb, hdr, description, source), "\n".join(details)

    def _phase_minutes(self, target: ProjectTarget, profile, phase_name: str) -> float:
        budget = target.phases.get(phase_name)
        if budget is not None:
            return budget.minutes
        if profile is None:
            return 0.0
        profile = self.repo.get_effective_profile(target.object_name) if profile is None else profile
        if phase_name == "NB Ha/OIII" and profile.nb_ha_oiii_hours:
            return profile.nb_ha_oiii_hours * 60.0
        if phase_name == "NB SII/OIII" and profile.nb_sii_oiii_hours:
            return profile.nb_sii_oiii_hours * 60.0
        if phase_name == "UV/IR" and profile.rgb_phase_minutes:
            return float(profile.rgb_phase_minutes)
        return 0.0

    def _refresh_targets(self):
        project = self.current_project
        self.target_table.setRowCount(0)
        if project is None:
            return
        self.target_table.setRowCount(len(project.targets))
        for row, target in enumerate(project.targets):
            info = self.catalog.get(target.object_name)
            rating = str(info["rating"]) if info else "?"
            (
                filters,
                split,
                rgb,
                hdr,
                description,
                source,
            ), details = self._profile_columns(target.object_name)
            profile = self.repo.get_effective_profile(target.object_name)

            name_item = QTableWidgetItem(target.object_name)
            name_item.setData(Qt.UserRole, target.object_name)
            name_item.setToolTip(details)
            self.target_table.setItem(row, 0, name_item)
            self.target_table.setItem(row, 1, QTableWidgetItem(rating))
            filters_item = QTableWidgetItem(filters)
            filters_item.setToolTip(details)
            self.target_table.setItem(row, 2, filters_item)

            ha_minutes = self._phase_minutes(target, profile, "NB Ha/OIII")
            sii_minutes = self._phase_minutes(target, profile, "NB SII/OIII")
            uv_minutes = self._phase_minutes(target, profile, "UV/IR")
            phases = (
                ("NB Ha/OIII", ha_minutes),
                ("NB SII/OIII", sii_minutes),
                ("UV/IR", uv_minutes),
            )
            for column, (phase_name, minutes) in enumerate(phases, start=3):
                value = "—"
                if minutes > 0:
                    value = (
                        f"{minutes:.0f}" if phase_name == "UV/IR" else f"{minutes / 60.0:.1f}"
                    )
                item = QTableWidgetItem(value)
                budget = target.phases.get(phase_name)
                if budget is not None:
                    item.setToolTip(
                        f"{phase_name}: {budget.minutes:.0f} min @ {budget.frame_seconds}s "
                        f"= {budget.frames()} frames"
                    )
                else:
                    item.setToolTip(details)
                self.target_table.setItem(row, column, item)

            hdr_item = QTableWidgetItem(hdr)
            hdr_item.setToolTip(hdr)
            lowered = hdr.lower()
            if "wymagany" in lowered or "required" in lowered:
                hdr_item.setForeground(QColor("#FF6B6B"))
                font = hdr_item.font()
                font.setBold(True)
                hdr_item.setFont(font)
            elif "opcjonal" in lowered or "optional" in lowered:
                hdr_item.setForeground(QColor("#FFD166"))
            self.target_table.setItem(row, 6, hdr_item)

            total = sum(phase.minutes for phase in target.phases.values()) / 60.0
            budget_item = QTableWidgetItem(f"{total:.2f}" if total else "—")
            budget_item.setToolTip(
                "\n".join(
                    f"{phase.phase}: {phase.minutes:.0f} min @ {phase.frame_seconds}s"
                    for phase in target.phases.values()
                )
                or "No phase budgets applied"
            )
            self.target_table.setItem(row, 7, budget_item)

            source_item = QTableWidgetItem(source)
            source_item.setToolTip(details)
            if source.startswith("derived"):
                source_item.setForeground(QColor("#FFD166"))
            self.target_table.setItem(row, 8, source_item)

            status = "ready" if target.phases else "no budget"
            if info is None:
                status = "not in catalogue"
            self.target_table.setItem(row, 9, QTableWidgetItem(status))

            description_item = QTableWidgetItem(description)
            description_item.setToolTip(details)
            self.target_table.setItem(row, 10, description_item)

    def show_target_profile(self, index=None):
        if self.current_project is None:
            return
        row = index.row() if index is not None else self.target_table.currentRow()
        if row < 0:
            return
        item = self.target_table.item(row, 0)
        if item is None:
            return
        name = item.data(Qt.UserRole)
        profile = self.repo.get_effective_profile(name)
        if profile is None:
            QMessageBox.information(
                self,
                "Target strategy",
                f"{name} has no strategy profile yet.\n\n"
                "Import the strategy workbook, or use a derived strategy once that "
                "feature is available.",
            )
            return
        (filters, split, rgb, hdr, description, source), details = self._profile_columns(name)
        box = QMessageBox(self)
        box.setWindowTitle(f"Strategy — {name}")
        box.setText(
            f"<b>{filters}</b><br>{split}<br>RGB (stars): {rgb}<br>"
            f"HDR: {hdr}<br>Source: {source}"
        )
        box.setDetailedText(details)
        box.exec()

    def _read_form(self) -> Optional[SchedulingProject]:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Project", "Project name is required.")
            return None
        start = self.start_edit.date()
        end = self.end_edit.date()
        period_start = date(start.year(), start.month(), start.day())
        period_end = date(end.year(), end.month(), end.day())
        if period_end < period_start:
            QMessageBox.warning(self, "Project", "End date must not be before start date.")
            return None
        project = self.current_project
        return SchedulingProject(
            id=project.id if project else None,
            name=name,
            period_start=period_start,
            period_end=period_end,
            latitude=self.observatory.get("latitude", 54.38),
            longitude=self.observatory.get("longitude", 18.49),
            gmt_offset=self.observatory.get("gmt_offset", 1.0),
            horizon_path=str(self.planning_settings.horizon_file or ""),
            priority=self.priority_combo.currentIndex(),
            state=self.state_combo.currentIndex(),
            twilight_altitude=self.twilight_spin.value(),
            min_altitude=self.min_alt_spin.value(),
            slot_minutes=self.slot_spin.value(),
            moon_index_limit=self.moon_spin.value(),
            notes=self.notes_edit.text().strip(),
        )

    # ------------------------------------------------------------------
    # Project actions
    # ------------------------------------------------------------------

    def new_project(self):
        today = date.today()
        self.current_project = None
        self.project_list.clearSelection()
        self.name_edit.setText(
            self._unique_project_name(f"{today.year}-{today.month:02d}")
        )
        self.start_edit.setDate(QDate(today.year, today.month, 1))
        last_day = (date(today.year + (today.month == 12), (today.month % 12) + 1, 1) - timedelta(days=1)).day
        self.end_edit.setDate(QDate(today.year, today.month, last_day))
        self.priority_combo.setCurrentIndex(1)
        self.state_combo.setCurrentIndex(1)
        self.slot_spin.setValue(self.planning_settings.slot_minutes)
        self.twilight_spin.setValue(self.planning_settings.twilight_altitude)
        self.min_alt_spin.setValue(self.planning_settings.min_altitude)
        self.moon_spin.setValue(self.planning_settings.moon_index_limit)
        self.notes_edit.clear()
        self.target_table.setRowCount(0)
        self.forecast_table.setRowCount(0)
        self.unscheduled_label.setText("")
        self._forecast_targets = []
        self._forecast_slots = []
        if hasattr(self, "forecast_details"):
            self.forecast_details.clear()

    def save_project(self):
        project = self._read_form()
        if project is None:
            return
        try:
            if project.id is None:
                project_id = self.repo.create_project(project)
            else:
                self.repo.update_project(project)
                project_id = project.id
        except Exception as exc:
            QMessageBox.critical(self, "Save failed", str(exc))
            return
        self.current_project = self.repo.get_project(project_id)
        self.refresh_projects()
        for index in range(self.project_list.count()):
            item = self.project_list.item(index)
            if item.data(Qt.UserRole) == project_id:
                self.project_list.setCurrentItem(item)
                break
        self._refresh_targets()

    def delete_project(self):
        if self.current_project is None:
            QMessageBox.information(self, "Project", "Select a project first.")
            return
        answer = QMessageBox.question(
            self,
            "Delete project",
            f"Delete '{self.current_project.name}' and its target list?",
        )
        if answer != QMessageBox.Yes:
            return
        self.repo.delete_project(self.current_project.id)
        self.current_project = None
        self.refresh_projects()
        self.new_project()

    # ------------------------------------------------------------------
    # Target actions
    # ------------------------------------------------------------------

    def add_marked_targets(self, force_prompt: bool = False):
        if not self._ensure_project_for_add(force_prompt):
            return
        marked = self.repo.get_session_candidates()
        if not marked:
            QMessageBox.information(
                self,
                "Add targets",
                "No targets are marked. Tick the Plan checkbox in the target list first.",
            )
            return
        existing = {target.object_name for target in self.current_project.targets}
        added = 0
        for name in sorted(marked - existing):
            profile = self._ensure_profile(name)
            phases = list(default_phase_budgets(profile).values()) if profile else []
            try:
                self.repo.add_target(self.current_project.id, name, phases)
                added += 1
            except Exception as exc:
                self.logger.error("Could not add %s: %s", name, exc)
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()
        if added == 0:
            QMessageBox.information(
                self,
                "Add targets",
                "The marked targets are already in this project.",
            )
        else:
            QMessageBox.information(
                self,
                "Add targets",
                f"Added {added} target(s) to '{self.current_project.name}'.",
            )

    def _unique_project_name(self, base: str) -> str:
        names = {summary.name for summary in self.repo.list_projects()}
        if base not in names:
            return base
        index = 2
        while f"{base} ({index})" in names:
            index += 1
        return f"{base} ({index})"

    def _ensure_project_for_add(self, force_prompt: bool = False) -> bool:
        """Select a project, or create one, before adding marked targets."""
        if self.current_project is not None and not force_prompt:
            return True
        summaries = self.repo.list_projects()
        if summaries:
            names = [summary.name for summary in summaries]
            choice, accepted = QInputDialog.getItem(
                self,
                "Add to project",
                "Choose a project (or use New to create one):",
                names,
                0,
                False,
            )
            if not accepted or not choice:
                return False
            for index in range(self.project_list.count()):
                item = self.project_list.item(index)
                if item.text().startswith(choice):
                    self.project_list.setCurrentItem(item)
                    break
            return self.current_project is not None

        today = date.today()
        default_name = self._unique_project_name(f"{today.year}-{today.month:02d}")
        name, accepted = QInputDialog.getText(
            self,
            "Create project",
            "No project exists yet. Name the first project:",
            text=default_name,
        )
        if not accepted or not name.strip():
            return False
        last_day = (
            date(today.year + (today.month == 12), (today.month % 12) + 1, 1)
            - timedelta(days=1)
        ).day
        project = SchedulingProject(
            name=self._unique_project_name(name.strip()),
            period_start=date(today.year, today.month, 1),
            period_end=date(today.year, today.month, last_day),
            latitude=self.observatory.get("latitude", 54.38),
            longitude=self.observatory.get("longitude", 18.49),
            gmt_offset=self.observatory.get("gmt_offset", 1.0),
            horizon_path=str(self.planning_settings.horizon_file or ""),
            priority=1,
            state=1,
            twilight_altitude=self.planning_settings.twilight_altitude,
            min_altitude=self.planning_settings.min_altitude,
            slot_minutes=self.planning_settings.slot_minutes,
            moon_index_limit=self.planning_settings.moon_index_limit,
        )
        try:
            project_id = self.repo.create_project(project)
        except Exception as exc:
            QMessageBox.critical(self, "Create project", str(exc))
            return False
        self.current_project = self.repo.get_project(project_id)
        self.refresh_projects()
        for index in range(self.project_list.count()):
            item = self.project_list.item(index)
            if item.data(Qt.UserRole) == project_id:
                self.project_list.setCurrentItem(item)
                break
        self._load_project_form(self.current_project)
        return True


    def import_strategy(self):
        """Import per-target filter strategy from the workbook."""
        path = self.planning_settings.profile_workbook
        if path is None or not Path(path).exists():
            selected, _ = QFileDialog.getOpenFileName(
                self, "Select strategy workbook", "", "Excel workbook (*.xlsx *.xlsm)"
            )
            if not selected:
                return
            path = Path(selected)
        from src.planning.profile_importer import ProfileImportError, import_profiles

        try:
            summary = import_profiles(
                path, self.db_manager.db_path, repository=self.repo
            )
        except ProfileImportError as exc:
            QMessageBox.critical(self, "Import failed", str(exc))
            return
        except Exception as exc:
            self.logger.error("Strategy import failed: %s", exc)
            QMessageBox.critical(self, "Import failed", str(exc))
            return
        message = (
            f"Imported {summary.imported} target profiles.\n"
            f"Matched rows: {summary.matched_rows}; unmatched: "
            f"{summary.unmatched_rows}; ambiguous: {summary.ambiguous}."
        )
        if summary.unmatched:
            message += "\n\nUnmatched: " + ", ".join(summary.unmatched[:10])
        QMessageBox.information(self, "Strategy import", message)
        if self.current_project:
            self.current_project = self.repo.get_project(self.current_project.id)
            self._refresh_targets()

    def _selected_target_name(self) -> Optional[str]:
        row = self.target_table.currentRow()
        if row < 0:
            return None
        item = self.target_table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    def _show_target_context_menu(self, position):
        if self.current_project is None:
            return
        index = self.target_table.indexAt(position)
        if not index.isValid():
            return
        self.target_table.selectRow(index.row())
        name = self._selected_target_name()
        if not name:
            return

        menu = QMenu(self)
        menu.addAction("Strategy details…", lambda: self.show_target_profile())
        menu.addAction("Edit budgets…", lambda: self.edit_budgets())
        menu.addAction(
            "Use recommended budgets", lambda: self.apply_profile_budgets()
        )
        menu.addSeparator()
        menu.addAction(
            "Replace region with components…", lambda: self.expand_region()
        )
        menu.addSeparator()
        row = self.target_table.currentRow()
        up = menu.addAction("Move up", lambda: self.move_target(-1))
        up.setEnabled(row > 0)
        down = menu.addAction("Move down", lambda: self.move_target(1))
        down.setEnabled(row < self.target_table.rowCount() - 1)
        menu.addSeparator()
        menu.addAction("Remove from project", lambda: self.remove_target())
        menu.exec_(self.target_table.viewport().mapToGlobal(position))

    def remove_target(self):
        name = self._selected_target_name()
        if self.current_project is None or not name:
            return
        self.repo.remove_target(self.current_project.id, name)
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()

    def edit_budgets(self):
        name = self._selected_target_name()
        if self.current_project is None or not name:
            QMessageBox.information(self, "Budgets", "Select a target first.")
            return
        target = next(
            (item for item in self.current_project.targets if item.object_name == name),
            None,
        )
        if target is None:
            return
        dialog = BudgetDialog(target, self)
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            self.repo.set_target_phases(target.id, dialog.phases())
        except Exception as exc:
            QMessageBox.critical(self, "Budgets", str(exc))
            return
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()

    def _get_enricher(self) -> CatalogueEnricher:
        if self._enricher is None:
            self._enricher = CatalogueEnricher(
                cache_path=data_dir() / "enrichment_cache.json",
                timeout=self.imaging_settings.enrichment_timeout,
            )
        return self._enricher

    def _on_enrichment_toggled(self, checked: bool):
        try:
            self.db_manager.save_setting(
                "imaging_enrichment_enabled", "yes" if checked else "no"
            )
        except Exception as exc:
            self.logger.warning("Could not persist enrichment setting: %s", exc)
        self.imaging_settings = replace(
            self.imaging_settings, enrichment_enabled=checked
        )
        self._enricher = None

    def _enrich_object(self, obj):
        """Return the object enriched by public catalogues, or the original."""
        if not self.imaging_settings.enrichment_enabled:
            return obj
        try:
            enriched, record = self._get_enricher().enrich(obj)
        except Exception as exc:
            self.logger.warning("Catalogue enrichment failed for %s: %s", obj.name, exc)
            return obj
        if record is None:
            return obj
        if enriched == obj:
            self.logger.info("%s: enrichment found no missing characteristics", obj.name)
            return obj
        note = f"Enriched from {record.source} (read-only, cached)."
        self.logger.info("%s %s", obj.name, note)
        return replace(enriched, notes=(enriched.notes + " " + note).strip())

    def _derive_for_target(self, name: str):
        obj = self.catalogue_objects.get(name)
        if obj is None:
            return None
        obj = self._enrich_object(obj)
        region = find_region_profile(
            obj, self.catalogue_objects, self.repo.get_profiles()
        )
        if region is not None:
            return region
        return derive_strategy(obj, self.imaging_settings)

    def _ensure_profile(self, name: str):
        """Return a profile, deriving (and storing) one when absent."""
        profile = self.repo.get_effective_profile(name)
        if profile is not None:
            return profile
        derived = self._derive_for_target(name)
        if derived is not None:
            try:
                self.repo.save_derived_strategy(derived)
            except Exception as exc:
                self.logger.error("Could not save derived strategy for %s: %s", name, exc)
                return None
        return derived

    def expand_region(self):
        if self.current_project is None:
            return
        name = self._selected_target_name()
        if not name:
            QMessageBox.information(
                self, "Expand to components", "Select a target first."
            )
            return
        obj = self.catalogue_objects.get(name)
        if obj is None:
            return
        components = find_region_components(
            obj, self.catalogue_objects, self.repo.get_profiles()
        )
        if not components:
            QMessageBox.information(
                self,
                "Expand to components",
                f"No workbook-profiled components were found inside {name}. "
                "This target may already be a component or too small to expand.",
            )
            return
        labels = ", ".join(component for component, _, _ in components)
        answer = QMessageBox.question(
            self,
            "Expand to components",
            f"{name} is a large region covered by: {labels}.\n\n"
            "Replace it with these component targets (keeping their workbook budgets)?",
        )
        if answer != QMessageBox.Yes:
            return
        existing = {target.object_name for target in self.current_project.targets}
        try:
            for component, profile, _ in components:
                if component in existing:
                    continue
                budgets = list(default_phase_budgets(profile).values())
                self.repo.add_target(
                    self.current_project.id, component, budgets
                )
            self.repo.remove_target(self.current_project.id, name)
        except Exception as exc:
            QMessageBox.critical(self, "Expand to components", str(exc))
            return
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()

    def apply_profile_budgets(self):
        if self.current_project is None:
            return
        selected = self._selected_target_name()
        targets = [
            target
            for target in self.current_project.targets
            if (selected is None or target.object_name == selected)
        ]
        applicable = []
        new_derived = []
        skipped = []
        for target in targets:
            profile = self.repo.get_effective_profile(target.object_name)
            if profile is None:
                profile = self._derive_for_target(target.object_name)
                if profile is None:
                    skipped.append(target.object_name)
                    continue
                new_derived.append(profile)
            budgets = default_phase_budgets(profile)
            if budgets:
                applicable.append((target, budgets, profile))
        if not applicable:
            QMessageBox.information(
                self,
                "Use recommended budgets",
                "No selected target has catalogue characteristics that allow a "
                "workbook or derived strategy."
                + ("\n\nNot in catalogue: " + ", ".join(skipped) if skipped else ""),
            )
            return

        preview = "\n".join(
            f"{target.object_name}: "
            + ", ".join(
                f"{phase.phase} {phase.minutes:.0f} min @ {phase.frame_seconds}s"
                for phase in budgets.values()
            )
            + f"  ({profile.origin})"
            for target, budgets, profile in applicable
        )
        box = QMessageBox(self)
        box.setWindowTitle("Use recommended budgets")
        box.setText(
            f"Apply recommended budgets to {len(applicable)} target(s)? "
            "This replaces their current phase budgets."
        )
        info = []
        if new_derived:
            info.append(
                f"{len(new_derived)} strategy(ies) will be derived and stored; "
                "workbook profiles are never changed."
            )
        if skipped:
            info.append("Not in catalogue: " + ", ".join(skipped))
        if info:
            box.setInformativeText("\n".join(info))
        box.setDetailedText(preview)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return

        try:
            for profile in new_derived:
                self.repo.save_derived_strategy(profile)
            for target, budgets, _ in applicable:
                self.repo.set_target_phases(target.id, budgets.values())
        except Exception as exc:
            QMessageBox.critical(self, "Use recommended budgets", str(exc))
            return
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()

    def move_target(self, offset: int):
        if self.current_project is None:
            return
        name = self._selected_target_name()
        if not name:
            return
        names = [target.object_name for target in self.current_project.targets]
        index = names.index(name)
        new_index = index + offset
        if new_index < 0 or new_index >= len(names):
            return
        names[index], names[new_index] = names[new_index], names[index]
        self.repo.reorder_targets(self.current_project.id, names)
        self.current_project = self.repo.get_project(self.current_project.id)
        self._refresh_targets()
        self.target_table.selectRow(new_index)

    # ------------------------------------------------------------------
    # Forecast and worksheet
    # ------------------------------------------------------------------

    def _target_infos(self) -> Dict[str, TargetInfo]:
        result = {}
        for target in self.current_project.targets if self.current_project else []:
            info = self.catalog.get(target.object_name)
            if info is None:
                continue
            result[target.object_name] = TargetInfo(
                target.object_name,
                info["ra_deg"],
                info["dec_deg"],
                info["rating"],
            )
        return result

    def run_forecast(self):
        if self.current_project is None:
            QMessageBox.information(self, "Forecast", "Select a project first.")
            return
        selected = self.forecast_date.date()
        night = date(selected.year(), selected.month(), selected.day())
        if not (
            self.current_project.period_start
            <= night
            <= self.current_project.period_end
        ):
            QMessageBox.warning(
                self,
                "Forecast",
                "Choose a night inside the project period "
                f"({self.current_project.period_start} to {self.current_project.period_end}).",
            )
            return
        try:
            forecast = forecast_night(
                self.current_project,
                self._target_infos(),
                self.horizon_profile,
                night,
            )
        except Exception as exc:
            self.logger.error("Forecast failed: %s", exc)
            QMessageBox.critical(self, "Forecast failed", str(exc))
            return
        self.forecast_table.setRowCount(len(forecast.slots))
        self._forecast_targets = [slot.target_name for slot in forecast.slots]
        self._forecast_slots = list(forecast.slots)
        for row, slot in enumerate(forecast.slots):
            local_start = slot.start + timedelta(
                hours=self.current_project.gmt_offset
            )
            local_end = slot.end + timedelta(hours=self.current_project.gmt_offset)
            allocations = {item.phase: item for item in slot.allocations}

            def allocation_text(phase_name: str) -> str:
                allocation = allocations.get(phase_name)
                if allocation is None or allocation.minutes <= 0:
                    return "—"
                if allocation.minutes >= 60:
                    return f"{allocation.minutes / 60.0:.1f} h"
                return f"{allocation.minutes:.0f} min"

            values = [
                slot.target_name,
                local_start.strftime("%H:%M"),
                local_end.strftime("%H:%M"),
                f"{slot.duration_hours:.1f} h",
                allocation_text("NB Ha/OIII"),
                allocation_text("NB SII/OIII"),
                allocation_text("UV/IR"),
                f"{slot.altitude:.1f}°",
                f"{slot.moon_index:.0f}",
            ]
            for column, value in enumerate(values):
                self.forecast_table.setItem(row, column, QTableWidgetItem(value))
            for column, phase_name in (
                (4, "NB Ha/OIII"),
                (5, "NB SII/OIII"),
                (6, "UV/IR"),
            ):
                allocation = allocations.get(phase_name)
                if allocation is not None:
                    self.forecast_table.item(row, column).setToolTip(
                        f"{phase_name}: {allocation.frames} frames "
                        f"@ {allocation.frame_seconds}s"
                    )
            self.forecast_table.item(row, 0).setToolTip(
                self._profile_columns(slot.target_name)[1]
            )
        if forecast.slots:
            self.forecast_table.selectRow(0)
        else:
            self.forecast_details.clear()
        self._fit_forecast_columns()
        reasons = [f"{item.target_name}: {item.reason}" for item in forecast.unscheduled]
        if forecast.window is None:
            self.unscheduled_label.setText("No astronomical dark window on this night.")
        elif reasons:
            self.unscheduled_label.setText("Not included — " + "; ".join(reasons))
        else:
            self.unscheduled_label.setText(
                "All project targets have a window at least as long as the minimum."
            )

    def _update_forecast_details(self):
        row = self.forecast_table.currentRow()
        if row < 0 or row >= len(self._forecast_targets):
            self.forecast_details.clear()
            return
        name = self._forecast_targets[row]
        text = self._profile_columns(name)[1]
        slot = self._forecast_slots[row] if row < len(self._forecast_slots) else None
        if slot is not None:
            text += "\n\nWindow allocation (10-frame rotation):"
            if slot.allocations:
                for allocation in slot.allocations:
                    text += (
                        f"\n  {allocation.phase}: {allocation.frames} frames "
                        f"@ {allocation.frame_seconds}s = "
                        f"{allocation.minutes / 60.0:.2f} h"
                    )
            else:
                text += "\n  no phase budgets applied"
            if slot.unallocated_minutes > 0:
                text += f"\n  unallocated: {slot.unallocated_minutes:.0f} min"
        self.forecast_details.setPlainText(text)

    def show_worksheet(self):
        if self.current_project is None:
            QMessageBox.information(self, "Worksheet", "Select a project first.")
            return
        worksheet = build_worksheet(
            self.current_project,
            self._target_infos(),
            self.planning_settings.filter_map,
            profiles={
                target.object_name: profile
                for target in self.current_project.targets
                for profile in [self.repo.get_effective_profile(target.object_name)]
                if profile is not None
            },
        )
        WorksheetDialog(worksheet, self).exec()

    # ------------------------------------------------------------------
    # Compatibility with main-window filter/update calls
    # ------------------------------------------------------------------

    def apply_filters(self, filters):
        return

    def update_astronomical_calculations(self):
        return
