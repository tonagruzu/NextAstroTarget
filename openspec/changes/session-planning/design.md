# Design

## Context

See `proposal.md` for motivation and `specs/` for the behavior contract.

- The shipped application is the PySide6 build (`main_pyside6.py`, `build_exe.spec`; tkinter is
  excluded). `ModernMainWindow` renders one content screen inside `object_data_container` and
  currently always instantiates `PySide6TargetSelectionGUI` (`src/gui/pyside6_target_selection.py`).
- Astronomy lives in `src/utils/astronomical_calculations.py`: sun/moon altitude and azimuth,
  local sidereal time, transit time, moon separation and moon index (0-100, higher is better).
  `calculate_sun_times` only solves fixed angles (-0.833°, -12°) for a date, so a generic twilight
  crossing is needed for -18°.
- The target table is populated from `Main` with a hard-coded `SELECT` and hard-coded column
  indices 0-17 in `pyside6_target_selection.py`.
- `DatabaseManager.initialize_database()` drops and recreates every sheet table
  (`_create_table_from_dataframe`), so the existing `liked` column is lost on re-import. New
  planning state must live in separate tables keyed by object name.
- Settings are split between the seeded `config/config.ini` (defaults) and the `app_settings`
  table (mutable UI values such as `size_min`). Runtime paths come from `src/paths.py`.
- `Matarnia_Horizon.hrz` is a `#Az El` file of degree pairs (0° = north, azimuth increasing east).
  The telescope PC's NINA profile is configured with this same file (user-confirmed), so the app
  treats the configured copy as authoritative rather than reading NINA profiles.
- `Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx` has a `Katalog DSO (Bortle 6)` sheet: header on
  row 4, 82 target rows, Polish headers (catalogue, name, size, rating, NB filter recommendation,
  NB frame seconds, NB integration hours, UV/IR frame seconds, UV/IR phase minutes, notes).
- Target Scheduler 5.9.6.1 is installed. It executes a NINA sequence with one Target Scheduler
  Container instruction; its planning engine decides the runtime order. Data entry uses the
  plugin's GUI: project (name, state, priority, minimum time/altitude, custom horizon, meridian
  window, filter-switch frequency, dither, grader), target (name, RA, Dec, rotation, ROI) and
  exposure plans (template, filter, exposure seconds, desired count) plus exposure-template
  values (gain, offset, bin, twilight level 0-3, moon avoidance). The hand-off mirrors those
  fields; the app does not read or write the plugin's database.

## Goals / Non-Goals

**Goals**

- Compute, per project target and night, contiguous intervals above the local obstruction and
  minimum altitude inside the dark window, with duration, peak altitude and the optimal window.
- Import per-target filter strategy from the versioned workbook without editing it.
- Collect candidates with a mark that is independent of `liked` and survives re-import.
- Manage scheduling projects covering a period (e.g. a month), each with a target list and
  per-phase exposure budgets that persist.
- Forecast any night inside a project's period and show a deterministic, non-overlapping timeline
  that fills the dark window and favours the best-rated visible targets.
- Produce a Target Scheduler hand-off worksheet from the project's stored budgets.
- Keep the existing target list behavior (filters, search, details, images) intact.

**Non-Goals**

- Multi-night planning, project merging, mosaics, weather, equipment FOV matching.
- Persisting generated night forecasts; a forecast is an on-demand view of the project.
- Tracking acquisition progress or remaining budget consumption; Target Scheduler owns that.
- Drag-and-drop or manual window retiming (the forecast reports opportunities, not a committed sequence).
- Changing the existing catalogue import, liked flag, ranking or filter semantics.
- Writing to the Target Scheduler database or calling its API; the plugin's GUI remains the entry
  point and the user's existing projects are never touched.
- Reading or editing NINA profiles; the app's configured location and horizon file are used, and
  the worksheet lists them as assumptions.
- Forcing Target Scheduler's runtime order to match the forecast timeline; TS schedules with its
  own planning engine and scoring rules.
- Reimplementing TS moon avoidance exactly; the app's moon index informs candidate selection and
  is reported in the forecast.

## Decisions

### 1. Horizon profile: standalone parser with linear interpolation

New `src/horizon/horizon_profile.py`:

- `HorizonProfile.from_file(path)` reads `#` comments, blank lines and whitespace/comma-separated
  pairs; validates that it has at least three points, azimuths in [0, 360) and elevations in
  [-10, 90]; normalizes, sorts and de-duplicates azimuths.
- `altitude_at(azimuth)` linearly interpolates between neighbouring points and wraps from the
  last point to the first (e.g. 350° -> 10°); an exact point returns its elevation.
- Azimuth convention is 0° = north, increasing east, matching `calculate_altitude_azimuth` and
  the `.hrz` file.
- Refraction is deliberately excluded; the profile is a geometric obstruction and the planning
  tolerance is minutes, not arcseconds.

Alternatives: a third-party horizon library (adds a dependency for ~50 lines of code); storing
the profile in the database (loses the portable file the user already maintains in Stellarium);
ArcGIS-style API lookup (offline app, no network dependency).

### 2. Visibility engine: sampled intervals refined by bisection

New `src/horizon/visibility.py`:

- `night_window(date, latitude, longitude, sun_altitude=-18)` finds evening/morning sun crossings
  by scanning at 10-minute steps from noon and bisecting to 1-minute precision.
- `target_visibility(...)` samples the dark window at 5-minute steps using the existing
  `calculate_altitude_azimuth`, marks `altitude >= max(profile.altitude_at(azimuth), min_altitude)`
  and merges runs into intervals; each boundary is refined by bisection to ≤1 minute, and gaps
  shorter than 5 minutes are merged so a momentary dip does not fabricate a second window.
- Peak altitude comes from the sampled interval; the interval containing
  `calculate_transit_time` is the optimal window. Results are frozen dataclasses
  (`VisibilityInterval`, `TargetVisibility`).
- Results are cached per (target, night date, settings signature) by the forecast and only the
  selected project's targets are evaluated — the 3000-object catalogue is never scanned.
- Validation target: within ±2 minutes of boundaries and ±0.3° of altitude; the workbook's
  "Optymalne okno" values are used as a ±15-minute sanity reference, not as an oracle.

Alternatives: astropy for precision (installed but currently unused; low-precision sun/moon is
already the app's convention); sub-minute sampling everywhere (slower with no planning benefit).

### 3. Additive planning schema keyed by object name

New `src/database/planning_repository.py`, `ensure_schema()` called at startup and after import:

- `target_flags(object_name TEXT PRIMARY KEY, session_candidate INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL)` — separate from `liked`, keyed like `object_media`, therefore
  untouched by the destructive `Main` re-import.
- `target_imaging_profiles(object_name TEXT PRIMARY KEY, catalog TEXT, display_name TEXT,
  rating INTEGER, nb_filters TEXT, nb_frame_seconds INTEGER, nb_integration_hours REAL,
  nb_ha_oiii_hours REAL, nb_sii_oiii_hours REAL, rgb_frame_seconds INTEGER,
  rgb_phase_minutes INTEGER, total_hours REAL, rationale TEXT, session_notes TEXT,
  source_file TEXT, imported_at TEXT)` — one profile per object.
- `scheduling_projects(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, period_start TEXT,
  period_end TEXT, priority INTEGER, state INTEGER, latitude REAL, longitude REAL,
  gmt_offset REAL, horizon_path TEXT, twilight_altitude REAL, min_altitude REAL,
  slot_minutes INTEGER, moon_index_limit REAL, notes TEXT, created_at TEXT, updated_at TEXT)`
  — the persistent unit: one project per period (for example a month). `state` mirrors the
  Target Scheduler values (0 Draft, 1 Active, 2 Inactive, 3 Closed).
- `project_targets(id INTEGER PRIMARY KEY, project_id INTEGER REFERENCES scheduling_projects(id)
  ON DELETE CASCADE, object_name TEXT NOT NULL, seq INTEGER NOT NULL, notes TEXT,
  UNIQUE(project_id, object_name))` — the project's ordered target collection.
- `project_target_phases(id INTEGER PRIMARY KEY, project_target_id INTEGER REFERENCES
  project_targets(id) ON DELETE CASCADE, phase TEXT NOT NULL, minutes REAL NOT NULL,
  frame_seconds INTEGER NOT NULL, UNIQUE(project_target_id, phase))` — the per-phase exposure
  budget and the frame length it was planned at (`NB Ha/OIII`, `NB SII/OIII`, `UV/IR`, extensible).
- IDs are allocated by the database; dates are ISO-8601; the schema version is recorded in
  `app_settings` (`planning_schema_version=1`) so later migrations can be additive.
- Flags and project targets whose object disappears after a catalogue refresh are retained but
  shown as "not in catalogue" instead of being deleted.

Alternatives: storing projects only as files (no cross-project queries, conflicts with
`data-persistence`); one nightly plan row (the user plans periods, not nights; a night is a
derived forecast); adding columns to `Main` (dropped on re-import); reusing `liked` (loses the
independence required by the spec).

### 4. Workbook import: header-name mapping and canonical designation keys

New `src/planning/profile_importer.py` using openpyxl `read_only=True, data_only=True`:

- Locate the sheet whose name starts with `Katalog DSO`; find the header row within the first ten
  rows by looking for `Katalog` and `Rekomendacja filtrów NB`; map columns by normalized header
  text, so added or reordered columns in a future version still import.
- Convert `5★` -> 5, sizes leave untouched (not needed for planning), missing optional values
  become NULL. `source_file` and `imported_at` record provenance.
- The workbook keeps `Proporcja NB` and `Udział Ha/OIII` as formulas without cached values, so the
  importer reads formulas and parses the `Ha:SII` ratio itself (including `1:0 (HOO)`), then computes
  the Ha/OIII and SII/OIII hours from the total NB integration. This is what makes SII-heavy targets
  receive more exposure than Ha; a missing ratio falls back to 50/50 and says so.
- Build the catalogue lookup from `Main`: object name (column A), alternative IDs
  (`Unnamed: 17`, column R) and nickname (`Unnamed: 16`, column Q). Canonical key = uppercase,
  punctuation collapsed, leading zeros removed from numeric suffixes (`IC 0434` == `IC 434`),
  multi-designations split on `+`, `/`, `,`, `&`. Nicknames match only as exact normalized text.
- Ambiguous keys (one key mapping to several objects) are not attached; the import summary reports
  `imported`, `matched`, `unmatched` and `ambiguous` counts, and unmatched rows are logged with
  their catalogue cell.
- Import is an explicit action (project screen/settings), not part of catalogue initialization,
  because the workbook is a separately versioned user artifact.

Alternatives: adding strategy columns to the compendium spreadsheet (not owned by the app and
breaks on every catalogue revision); bundling the workbook (filename/version churn, licence
questions); matching only by display name (the catalogue uses zero-padded IDs such as `IC 0434`).

### 5. Candidate marking in the target table

- Add a `Plan` checkbox column at index 1 (after `❤️`), shifting the existing columns. Replace the
  hard-coded indices in `pyside6_target_selection.py` (`update_table_display`,
  `set_moon_index_item`, alignment rules, sorting) with `COL_*` constants so the shift happens once.
- Check state is loaded from `target_flags` and persisted on toggle. A context-menu action and a
  header-level "Mark all shown" action cover bulk marking; selection model and double-click detail
  behavior stay unchanged.

Alternative: a separate dialog with a multi-select list (extra step for the common single mark).

### 6. Scheduling projects screen and navigation

- New `src/gui/pyside6_session_planner.py` (`QWidget`), created on demand and hosted in
  `object_data_container`, like the target screen. A header button (`Scheduling Projects`) and a
  `Back to targets` action switch screens.
- `ModernMainWindow` already calls `apply_filters()` behind `hasattr` and calls
  `update_astronomical_calculations()` behind an `AttributeError` guard; the planner implements
  safe no-op versions so the existing buttons cannot break it.
- Layout: a project list with New/Edit/Delete; the selected project's settings (period, priority,
  constraints); its target table (object, rating, phase budgets, status, notes) with Add marked /
  Remove / move up-down; and a night forecast panel.
- Forecast controls: night date (defaults to the observation date, constrained to the project
  period), slot minutes (default from the project), moon limit, horizon picker, strategy import,
  filter mapping. Actions: Forecast, Target Scheduler worksheet, Copy, Export CSV.
- Forecast table: sequence, object, local start/end, minutes, filter phases, altitude, moon
  separation, moon index. Times are computed in UTC and displayed with the observatory GMT offset
  (same approach as the target screen). The table is a forecast; the worksheet states that
  Target Scheduler decides the runtime order.

### 7. Night forecast: horizon windows, not fixed slots

New `src/planning/forecast.py`, pure functions with no Qt imports:

- Input is the project (period, constraints, target list with budgets) plus a night inside the
  period; the project row is read-only for the duration of the forecast.
- For each target, `target_visibility` computes the path across the sky against the interpolated
  `Matarnia_Horizon.hrz` profile. The result is one or more exact visibility intervals; the
  interval with the highest peak altitude is the target's window of opportunity.
- The project's `slot_minutes` (legacy storage name) is the **minimum window duration**, not a
  fixed exposure slot. A target whose chosen window is shorter is omitted with
  `window shorter than N minutes`.
- Moon eligibility is sampled over each visibility interval. If a moon limit is set, the window is
  clipped to the eligible sub-interval and the target is skipped when no eligible window remains.
- The window is allocated across the target's filter phases in **10-frame rotations**: each active
  filter takes up to 10 frames per cycle; a phase whose required frames are collected leaves the
  rotation and its remaining cycles go to the others. Leftover time after every phase completes is
  reported as unallocated rather than filled with invented frames.
- The forecast reports one booked time per filter (Ha/OIII, SII/OIII, UV/IR) and no longer shows a
  single dominant phase column.
- Windows may overlap: they describe when a target can be imaged, not a committed sequence. The
  forecast does not consume budgets; it reports each target's stored budget for context.
- Reasons for excluded targets (`no visibility`, `window shorter than N minutes`, `moon`, `not in
  catalogue`) are returned and shown below the table.
- Alternatives: fixed-slot scheduling (misrepresents the actual opportunity and was rejected after
  review); ILP scheduling (unnecessary once windows are reported); persisting forecasts (the
  project is the plan, a night is a view).


### 8. Scheduling project persistence

- Create/edit stores the project settings and period; the target list is edited in place and
  ordered by `seq`; deleting a project cascades its targets and phases behind a confirmation.
- Targets reference object names; a name missing from the current catalogue is shown as
  "not in catalogue" rather than removed, and its stored budgets are kept.
- A project is one row per period (typically a month), so the same target list is available every
  clear night in that period without regeneration. No autosave.

### 9. Target Scheduler hand-off worksheet

New `src/planning/ts_worksheet.py` (pure row model) and a small PySide6 view/dialog in the
project screen:

- **Form.** The worksheet is a read-only document generated from the selected scheduling project
  and its stored target budgets. It has four sections whose labels mirror the Target Scheduler GUI
  (verified against the installed 5.9.6.1):
  1. *Assumptions*: latitude, longitude, horizon file, twilight threshold, project period, slot
     minutes, and the note that TS chooses the runtime order.
  2. *Project*: Name (project name), State (project state mapped to the TS values), Priority,
     Minimum Time (slot minutes), Minimum Altitude (project setting), Maximum Altitude 0,
     Use Custom Horizon `Yes` with the horizon file name, Horizon Offset 0, Meridian Window 0,
     Filter Switch Frequency 0, Dither Every 0, Enable Grader `Yes`; the worksheet also states the
     project period so the user knows when to activate the TS project (TS has no start/end dates).
  3. *Targets*: object name, RA `HHh MMm SSs` (from `ra_degrees / 15`), Dec `±DD° MM′ SS″`,
     Rotation 0, ROI 100, Active `Yes`, plus the stored total budget as reference.
  4. *Exposure plans*: one row per stored phase with Template name, Filter, Exposure seconds and
     Desired count = `floor(budget minutes × 60 / frame seconds)`. Phases producing less than one
     frame are omitted with a note; a target with no budget is listed with
     "no exposure plan suggested".
- **Budgets, not slots.** Desired counts come from the project's per-phase budgets (the targets'
  planned integration for the period), not from a single night's forecast slot, because TS
  carries counts across the whole project. A night forecast is shown only as reference.
- **Exposure templates.** A separate section suggests values for a new template per phase: Name,
  Filter, Default Exposure (frame seconds), Gain -1, Offset -1, Bin 1, Readout -1, Twilight Level
  mapped from the project (Nighttime 0 = sun below -18°, Astronomical 1 = -12°, Nautical 2 = -6°,
  Civil 3 = 0), Minutes Offset 0 and moon avoidance off. These are suggestions; the user's
  existing templates are reused by name where they already match.
- **Filter mapping.** Phase -> filter-wheel name comes from `[Planning] filter_map`; the worksheet
  shows unmapped phases explicitly instead of inventing a name, and lists a target with no budget
  as "no exposure plan suggested".
- **Output.** The view supports selecting/copying the whole sheet (TSV text on the clipboard) and
  exporting the same row model as CSV; both are generated from one structure so displayed and
  exported values cannot diverge. CSV is written to a temporary file and atomically replaced,
  with the temp removed on failure.
- **No external coupling.** Nothing is read from or written to NINA, Target Scheduler or its
  database; the worksheet is the only hand-off. Labels live in one table so a future TS GUI change
  is a one-place edit.
- **Entry aid.** Values are ordered top-to-bottom in the same sequence as the TS target dialog, and
  each target block is self-contained, so the user can enter one target, its exposure-plan rows and
  move on without re-reading the forecast.

Alternatives: writing the TS database (explicitly declined; would need schema tracking,
transactions, ownership and backups); a NINA Advanced Sequencer JSON (fixed order, bypasses TS);
a bare CSV (unclear which value belongs in which TS field); reading the project back from TS (the
read-only API exists but is unnecessary for a manual hand-off).

### 10. Settings and paths

- `config/config.ini` gains `[Planning]`: `horizon_file` (default `Matarnia_Horizon.hrz`),
  `profile_workbook`, `slot_minutes=60` (stored name for the minimum window), `twilight_altitude=-18`, `min_altitude=30`,
  `moon_index_limit=0`, `filter_map` (phase -> filter-wheel name).
- Mutable values are mirrored in `app_settings` (`planning_*`) so packaged runs keep user choices;
  `config.ini` supplies defaults, matching how size filters already work.
- Missing horizon/profile files are non-fatal: the app reports the path once and falls back to a
  flat 0° horizon with a visible warning, never silently. A malformed file keeps the previous
  valid profile.

### 11. Testing

- New `tests/` pytest package (pytest is already in `requirements.txt`); existing ad-hoc
  `test_*.py` scripts in the repository root remain untouched.
- Unit tests: horizon parsing/interpolation incl. north wrap, twilight crossing, interval
  splitting/merging, designation canonicalization and matching, forecast ordering/clamping/moon
  exclusion/determinism, repository round-trip on a temporary database.
- Project tests: create/edit/delete, period and settings persistence, target add/remove/order,
  budget defaults from the profile, and a target missing from the catalogue.
- Worksheet tests: row model and ordering, RA/Dec sexagesimal formatting, desired counts from
  budgets (including a phase shorter than one frame), mapped/unmapped phases, target without a
  budget, clipboard text equal to the CSV rows, and a failed CSV write leaving no file.
- Manual acceptance: three targets' computed windows compared with the workbook's optimal windows
  (±15 minutes); create a monthly project with two targets, generate a worksheet and enter it in
  the Target Scheduler GUI, then confirm the scheduler accepts the project and builds the expected
  exposures.

## Risks / Trade-offs

- **Worksheet drifts from the Target Scheduler GUI** -> one label/field table verified against the
  installed 5.9.6.1, and a manual entry check at release; a changed TS dialog is a one-place edit.
- **Manual entry mistakes** -> self-contained per-target blocks, copy/CSV from the same row model,
  and counts derived from stored budgets so a miscount is traceable.
- **TS chooses its own runtime order** -> the worksheet states that a night timeline is a forecast
  and that TS decides order with its own rules.
- **Budget drift versus actual acquisition** -> the app does not consume budgets; it states that
  Target Scheduler tracks acquisition, and budgets can be edited when a project changes.
- **Filter names differ per rig** -> phases map through an explicit setting; unmapped phases are
  shown as such instead of being guessed.
- **Forecast assumptions differ from the NINA profile** -> the worksheet lists the latitude,
  longitude and horizon file used. The telescope PC uses this same `Matarnia_Horizon.hrz`
  (user-confirmed); if the profile location changes, the listed values are the check.
- **Low-precision astronomy** (no refraction, simplified lunar model) -> conservative geometric
  horizon test, documented ±2 min / ±0.3° tolerance; astropy remains available for a later upgrade.
- **Workbook layout churn** -> header-name mapping, tolerant parsing, import summary with
  unmatched/ambiguous counts, stored source file and import date.
- **Target table column shift** -> `COL_*` constants and a regression test asserting the row
  contents in display order.
- **Forecast runtime** -> windows computed only for the selected project's targets and cached per
  settings; a night is ~144 five-minute samples per target.
- **Existing `liked` flag is still lost on re-import** (pre-existing behavior) -> out of scope,
  but the new flag table demonstrates the durable pattern; a follow-up can migrate `liked`.
- **Project settings change after sharing a worksheet** -> the worksheet is regenerated from the
  current project and states its period and settings; the exported CSV is a snapshot.

## Migration Plan

1. Ship `ensure_schema()` as an additive, idempotent step after the database is confirmed present
   and after every catalogue import; no changes to `Main`.
2. Add `[Planning]` defaults; existing configs keep working through fallbacks and are not rewritten.
3. No external system is touched: the worksheet is generated in the app and copied/exported only
   on request.
4. Update README/user manual and bump the version; no data conversion is needed.
5. Rollback: old builds ignore the added tables, and deleting the feature modules leaves a valid
   catalogue; scheduling projects and their budgets remain in the database for a later version.

