# Tasks

## 1. Foundation: tests and planning settings

- [x] 1.1 Add a `tests/` package with `conftest.py` (repo root on `sys.path`) and `pytest.ini` (testpaths, quiet); verify `python -m pytest tests -q` runs and reports zero collected tests without import errors
- [x] 1.2 Add a `[Planning]` section to `config/config.ini` with `horizon_file`, `profile_workbook`, `slot_minutes=60`, `twilight_altitude=-18`, `min_altitude=30`, `moon_index_limit=0`, `filter_map`, and a test that missing keys fall back to these defaults
- [x] 1.3 Add a `PlanningSettings` dataclass/loader that reads `config.ini` defaults overridden by `app_settings` (`planning_*`) and resolves relative paths against `paths.app_home()`; verify with a test covering config-only, override and absolute-path cases

## 2. Horizon profile

- [x] 2.1 Implement `src/horizon/horizon_profile.py` parsing `.hrz` files (comments, blank lines, whitespace/comma separators) with validation of point count, azimuth and elevation ranges; verify tests for a valid profile and for malformed files
- [x] 2.2 Implement `HorizonProfile.altitude_at()` linear interpolation including the 350°→10° north wrap and exact-point return; verify unit tests for between-point, wrap and exact-point cases
- [x] 2.3 Wire the configured horizon file into startup: remember the selected path in `app_settings`, report an unreadable/malformed file with its path, keep the previous valid profile and otherwise fall back to a flat 0° horizon with a visible warning; verify with a manual startup check and a test for the fallback/report behavior
- [x] 2.4 Document the horizon file format and the new setting in `README.md`; verify the documented steps work with the repository's `Matarnia_Horizon.hrz`

## 3. Visibility engine

- [x] 3.1 Implement `night_window()` in `src/horizon/visibility.py` solving sun altitude crossings for a configurable twilight angle (default -18°) by coarse scan plus bisection; verify tests against `calculate_sun_position` at the computed boundaries
- [x] 3.2 Implement `target_visibility()` producing merged intervals above the interpolated obstruction and minimum altitude, refined boundaries and short-gap merging; verify tests for fully visible, rise-above-obstruction, two-interval and never-visible cases
- [x] 3.3 Add duration, peak altitude and optimal-window (transit interval) reporting to the visibility result; verify tests for duration arithmetic and transit-in-second-interval selection
- [x] 3.4 Add caching keyed by target, night and settings signature, and confirm only explicitly requested targets are evaluated; verify a test that a repeated request does not recompute and a timing check on the full marked set
- [ ] 3.5 Compare computed windows for three workbook targets (e.g. IC 405, IC 443, NGC 2174) with the `Optymalne okno` column in the strategy workbook and record the deviation in the change notes; verify deviations stay within 15 minutes

## 4. Planning data model

- [x] 4.1 Implement `src/database/planning_repository.py` with `ensure_schema()` creating `target_flags`, `target_imaging_profiles`, `scheduling_projects`, `project_targets` and `project_target_phases` idempotently and recording `planning_schema_version`; verify a test that running it twice on a temporary database leaves one copy of each table
- [x] 4.2 Add target-flag read/write methods (`set_session_candidate`, `get_session_candidates`, `clear_session_candidates`); verify round-trip tests on a temporary database
- [x] 4.3 Call `ensure_schema()` after database validation at startup and after every catalogue import; verify by launching the app against a copy of the catalogue and checking the tables exist, and by re-importing and confirming flags/projects/profiles remain
- [x] 4.4 Add a test that seeds marks, a project with targets and budgets, and a profile, re-runs the import path against a temporary database copy and confirms all three survive (covers the `data-persistence` delta)
- [x] 4.5 Add repository methods for projects, project targets and phase budgets (create/update/delete/list, add/remove/reorder target, set phase budget) with cascade delete; verify round-trip and cascade tests on a temporary database

## 5. Strategy profile import

- [x] 5.1 Implement designation canonicalization (uppercase, whitespace/punctuation collapse, leading-zero removal, multi-designation split) in `src/planning/profile_importer.py`; verify unit tests for `IC 0434`/`IC 434`, `Sh2-155`, and `IC 434 + NGC 2024`
- [x] 5.2 Implement workbook reading: sheet discovery, header-row detection, mapping of the Polish strategy columns (NB filters, NB frame, integration hours, Ha/OIII and SII/OIII shares, UV/IR frame and phase, notes, rating); verify against the repository workbook with 82 rows imported and no header guess failures
- [x] 5.3 Implement catalogue matching against `Main` object name, alternative IDs (`Unnamed: 17`) and nickname, with ambiguous matches skipped; verify tests for a match by name, a match by alternative ID, an ambiguous key and an unmatched row
- [x] 5.4 Persist imported profiles (replace on re-import) and return a summary of imported/matched/unmatched/ambiguous counts; verify tests for re-import producing exactly one profile per object and for an unreadable workbook leaving existing profiles untouched
- [x] 5.5 Add a profile lookup used by the UI (`get_profile(object_name)`) and store `source_file`/`imported_at`; verify with a test asserting the lookup returns the expected filter recommendation for a matched object and `None` for an unmatched one

## 6. Candidate marking in the target list

- [x] 6.1 Replace hard-coded table column indices in `src/gui/pyside6_target_selection.py` with `COL_*` constants and add a regression test for row population order (object, RA, altitude, moon index columns)
- [x] 6.2 Add the `Plan` checkbox column at index 1, load its state from `target_flags` and persist toggles; verify manually that a mark survives a restart and with a test for the checkbox-to-repository call
- [x] 6.3 Add bulk marking actions (context menu and "Mark all shown") that apply to the current filtered list; verify manually that marks apply to filtered rows only and that clearing removes all marks
- [x] 6.4 Confirm the existing target list behavior still works after the column change: sorting, search, moon-index colouring, double-click details, images and filters; verify by running the existing ad-hoc `test_*.py` scripts that cover those areas

## 7. Night forecast core

- [x] 7.1 Implement the horizon-derived window of opportunity per target (best visibility interval) with deterministic ordering by start, rating and name; verify shuffled input yields one identical result
- [x] 7.2 Implement the minimum-window threshold using the project setting (formerly "slot duration"); verify a target shorter than the minimum is excluded with a reason and a target at or above it is shown
- [x] 7.3 Implement moon eligibility (index sampled over the visibility, window clipped to the eligible sub-interval, `moon` reason when never eligible); verify tests for an excluded target and a clipped window
- [x] 7.4 Return and surface exclusion reasons (`no visibility`, `window shorter than N minutes`, `moon`, `not in catalogue`); verify tests for each reason and manual review of the status label
- [x] 7.5 Add window condition reporting (actual start/end, duration, altitude, moon separation and index, per-filter allocation and stored budget); verify with a test on a target with budgets and one without
- [x] 7.6 Verify a forecast leaves the stored project, target list and budgets unchanged (read-only guarantee) with a repository-level test
- [x] 7.7 Implement 10-frame circular allocation across filter phases with completed phases leaving the rotation and unallocated time reported; verify with allocation tests

## 8. Scheduling projects screen and navigation

- [x] 8.1 Create `src/gui/pyside6_session_planner.py` with a project list and New/Edit/Delete, project settings (period, priority, constraints), a target table with phase budgets, a night forecast panel and action buttons, following the existing dark stylesheet; verify it opens without errors
- [x] 8.2 Add planner navigation to `ModernMainWindow`: a header button, `show_session_planner_screen()` and a back action, and make the existing `apply_filters`/`update_astronomical_calculations` calls safe for the planner; verify switching screens repeatedly does not raise and target-screen filters still work
- [x] 8.3 Connect Forecast to the forecast core for the selected project and night, and display the timeline and unscheduled reasons; verify on a project with at least three targets that slots are ordered and fit the dark window
- [x] 8.4 Connect the strategy import action and show its imported/unmatched summary in the UI; verify importing the repository workbook reports the expected counts
- [x] 8.5 Add the Target Scheduler worksheet action and view to the project screen, with Copy and Export CSV and the forecast/assumptions note; verify the worksheet opens for a project and its values match the stored targets and budgets
- [x] 8.6 Add project-screen help text to the in-app Help dialog and the README feature list; verify the described controls match the screen

## 9. Scheduling project management

- [x] 9.1 Implement project create/edit/delete in the screen and repository, including period validation (end after start) and delete confirmation; verify tests for valid/invalid periods and cascade delete
- [x] 9.2 Implement the target list: add marked targets, remove, reorder, and edit phase budgets with defaults from the imaging profile; verify tests for defaults, manual budgets, reordering and a target without a profile
- [x] 9.3 Handle catalogue drift: keep project targets whose object is missing and flag them in the UI instead of dropping them; verify with a temporary database missing one project target
- [x] 9.4 Update scheduling-project documentation in the README/user help; verify the described create/add-budget/forecast/worksheet flow matches the UI

## 10. Target Scheduler hand-off worksheet

- [x] 10.1 Build the worksheet row model (`src/planning/ts_worksheet.py`) from the selected project with exact TS field labels and project-derived values (state, priority, minimum time/altitude, custom horizon, meridian window, filter switch frequency, dither, grader) plus period and assumptions; verify a field-by-field test against the design
- [x] 10.2 Add the target section with TS-format RA/Dec (sexagesimal from `ra_degrees/15`), rotation 0, ROI 100, active state and the stored total budget as reference; verify formatting tests including a negative Dec and a target without coordinates
- [x] 10.3 Add exposure-plan rows from the stored phase budgets: template name, mapped filter, exposure seconds and `floor(minutes×60/seconds)` desired count; omit and report a phase shorter than one frame and flag a target without a budget; verify count, omission and flag tests
- [x] 10.4 Add the exposure-template suggestion section and phase→filter mapping (twilight level 0-3 from the project, gain/offset -1, bin 1, readout -1, moon avoidance off); verify tests for mapped/unmapped phases and the twilight mapping
- [ ] 10.5 Add the worksheet view with Copy (TSV to clipboard) and Export CSV from the same row model; verify displayed and exported rows are identical and a failed CSV write leaves no file
- [ ] 10.6 Generate a worksheet for a two-target monthly project (one with a profile, one without), enter it in the Target Scheduler GUI, and confirm the plugin accepts the project/targets/exposure plans and builds the expected exposures; verify the desired counts match the stored budgets and record the TS version used

## 11. Integration verification and release notes

- [ ] 11.1 Run the full manual flow against `data/astro_targets.db`: mark three targets, import the strategy workbook, create a monthly project, add the targets with budgets, forecast two different nights, reopen the project, produce the Target Scheduler worksheet, and confirm its values can be entered in the plugin; verify each step in the change notes
- [ ] 11.2 Run `python -m pytest tests -q` and confirm all new tests pass, then run the existing ad-hoc `test_*.py` scripts that touch the target list
- [x] 11.3 Update `CHANGELOG.md` and the README roadmap/version information for the session planning feature; verify the documented version matches `config/config.ini` and the build spec
- [ ] 11.4 Build the single-file executable with `build_single_exe.ps1` and confirm the planner, horizon file, strategy import and Target Scheduler worksheet work in the packaged app with data beside the executable

## Workflow follow-up

- Review the completed change with the user, then archive it with OpenSpec and verify the archived specs.
