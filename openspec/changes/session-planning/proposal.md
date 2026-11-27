# Proposal

## Why

Today the target list ranks objects by altitude at one chosen moment and knows nothing about the
observatory's real obstruction horizon or about the filter strategy the user has worked out per
object. Planning a night therefore means juggling the app, `Matarnia_Horizon.hrz` and
`Katalog_DSO_456mm_ASI533MC_Bortle6-v10.xlsx` by hand, and then rebuilding the resulting sequence
in NINA's Target Scheduler plugin. A dedicated planning step turns the catalogue into a
horizon-aware, filter-aware scheduling project that can be handed off and executed.

## What Changes

- **Custom horizon**: load a `.hrz` obstruction profile (azimuth/elevation pairs), interpolate it,
  and compute which parts of the night a target is actually above the local horizon inside the
  dark window. Report time above the obstruction and the best imaging window. The repository's
  `Matarnia_Horizon.hrz` is the default profile, matching the telescope PC's NINA profile.
- **Imaging profile import**: import the per-target filter/strategy recommendations from the
  `Katalog_DSO_456mm_ASI533MC_Bortle6-*.xlsx` workbook (recommended narrowband filters, frame
  length, integration hours, RGB phase) into the database, matched to catalogue targets.
- **Session candidates**: a new target mark, separate from the existing "liked" flag, to collect
  objects on the target list into a planning collection.
- **Scheduling projects**: persistent projects covering a period (for example one per month), each
  holding a target list with per-filter-phase exposure budgets; projects are created, edited,
  reopened and deleted, and survive restarts and catalogue re-imports.
- **Night forecast**: for any night inside a project's period, a horizon-aware timeline is
  generated on demand from the project's targets (per-slot duration, dark window filled, horizon
  and moon constraints respected); the forecast does not change the stored project or budgets.
- **Target Scheduler hand-off**: produce a worksheet that mirrors the Target Scheduler plugin's
  project, target and exposure-plan fields, with TS-formatted RA/Dec, suggested filter names,
  frame lengths and desired frame counts derived from the stored phase budgets, so the project can
  be entered in the plugin's GUI quickly and without mistakes.
- **Execution model**: a night timeline is a forecast; Target Scheduler's planning engine decides
  the actual target order at runtime using its own horizon and twilight rules (the worksheet says
  so explicitly). Acquisition progress stays in Target Scheduler, not in this app.
- Non-breaking: existing target list, filters, liked flag and startup flow are unchanged; new
  tables are added next to the existing ones.

## Capabilities

### New Capabilities

- `custom-horizon`: loading an obstruction profile, interpolating it by azimuth, and deriving
  obstruction-aware visibility windows and imaging windows for a target and night.
- `imaging-profiles`: importing and storing per-target imaging strategy (recommended filters,
  narrowband frame length, integration budget, RGB phase) from the strategy workbook.
- `session-planning`: marking session candidates, managing scheduling projects with target budgets,
  forecasting a night and producing a Target Scheduler hand-off worksheet.

### Modified Capabilities

- `data-persistence`: add the guarantee that session candidates, scheduling projects and imported
  imaging profiles survive a catalogue re-import, in addition to the existing settings guarantee.

## Impact

- New modules: horizon profile parsing/interpolation, visibility-window calculation built on
  `src/utils/astronomical_calculations.py`, imaging-profile importer, scheduling-project
  repository, night forecast, and the Target Scheduler worksheet formatter.
- Database: new tables (`target_flags`, `target_imaging_profiles`, `scheduling_projects`,
  `project_targets`, `project_target_phases`) created idempotently at startup; `Main` table
  untouched.
- GUI: new Scheduling Projects screen reached from the main window (project list, target list with
  budgets, night forecast, worksheet), and a marking action on the target list; no change to
  existing columns or filters.
- Configuration: horizon file path, strategy workbook path, default slot duration and
  phase→filter mapping added to `config/config.ini` / `app_settings`.
- No writes to NINA, Target Scheduler or any other external program; the hand-off is a document
  in the app plus clipboard/CSV output.
- Dependencies: no new runtime dependency (openpyxl, PySide6, stdlib only).
- Tests: new tests for horizon interpolation, window calculation, profile matching, night
  forecast, project persistence and Target Scheduler worksheet formatting (RA/Dec, counts, filter
  names).
