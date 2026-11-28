# Spec Delta

## Purpose

Manages imaging scheduling projects that cover a period such as a month, each holding a target
collection with exposure budgets, a horizon-aware forecast for any night, and a Target Scheduler
hand-off worksheet.

## ADDED Requirements

### Requirement: Targets can be marked as session candidates

The target list SHALL offer a session-candidate mark that is independent of the existing liked
flag, and a target's candidate state SHALL be shown in the list and preserved between runs.

#### Scenario: Mark a target for planning
- **WHEN** the user marks a target as a session candidate
- **THEN** the target can be added to a scheduling project and is shown as marked in the list

#### Scenario: Candidate mark is independent of liked
- **WHEN** a target is liked but not marked, or marked but not liked
- **THEN** the two states are reported separately and neither changes the other

#### Scenario: Marked target survives restart
- **WHEN** the application is restarted after targets were marked
- **THEN** the same targets are still marked as session candidates

### Requirement: Scheduling projects are created and managed

The application SHALL let the user create, edit, rename and delete scheduling projects, each with
a name, start and end date, priority, location, horizon file, twilight threshold, minimum altitude,
minimum window duration, moon limit and notes, and SHALL list them for selection.

#### Scenario: Create a monthly project
- **WHEN** the user creates a project named for a month with a start and end date
- **THEN** the project is stored and appears in the project list

#### Scenario: Edit project settings
- **WHEN** the user changes a project's period or constraints
- **THEN** the changed values are used for the next forecast and worksheet

#### Scenario: Delete a project
- **WHEN** the user deletes a project and confirms
- **THEN** the project and its target list are removed and it no longer appears in the list

### Requirement: Project targets carry exposure budgets

A selected project SHALL accept marked catalogue targets and let the user remove and order them;
each entry SHALL store a per-filter-phase exposure budget (hours or minutes) defaulted from the
target's imaging profile, and the list SHALL persist between runs.

#### Scenario: Add a marked target
- **WHEN** the user adds a marked target to a project
- **THEN** it appears in the project with the phase budgets from its imaging profile

#### Scenario: Adjust a budget
- **WHEN** the user edits a target's phase budget
- **THEN** the changed budget is used in the worksheet and is still present after a restart

#### Scenario: Target without a profile
- **WHEN** a target has no imaging profile
- **THEN** it can still be added, with empty budgets the user can fill in

#### Scenario: Remove a target
- **WHEN** the user removes a target from a project
- **THEN** it disappears from that project's target list and the catalogue is unchanged

### Requirement: Any night in the project period can be forecast

For a selected project and a night inside its period, the application SHALL compute each target's
obstruction-aware window of opportunity from its path across the sky and the local horizon, without
modifying the project, its budgets or its target list.

#### Scenario: Window reflects the horizon path
- **WHEN** the user forecasts a night for a project with visible targets
- **THEN** each target's start and end are the times it is above the obstruction horizon inside the dark window

#### Scenario: Windows may overlap
- **WHEN** two project targets are visible at the same time
- **THEN** both windows are shown even though they overlap, because they are opportunities rather than fixed slots

#### Scenario: Minimum window filters targets
- **WHEN** a target's usable window is shorter than the project's minimum window
- **THEN** it is omitted and reported with a reason

#### Scenario: Forecast date changes the result
- **WHEN** the user forecasts a different night in the same project
- **THEN** visibility, ordering and included targets reflect that night

#### Scenario: Target outside its visibility is skipped
- **WHEN** a project target has no visible interval on the forecast night
- **THEN** it is omitted and reported with a reason

#### Scenario: Forecast does not change the project
- **WHEN** a forecast is generated
- **THEN** the stored project, its target list and its budgets are unchanged

### Requirement: Forecast windows state the observing conditions

Each forecast window SHALL report the target, its actual start and end time, its duration, altitude,
moon separation and moon index, and the booked time for each filter phase.

#### Scenario: Window shows conditions
- **WHEN** a window is generated for a project target
- **THEN** it shows the horizon-derived time range, duration, altitude, moon values and a separate booked time for Ha/OIII, SII/OIII and UV/IR

#### Scenario: Moon limit excludes a target
- **WHEN** a target's moon index is worse than the project limit for its whole visibility
- **THEN** it is not shown as a usable window and the reason is reported

### Requirement: Forecast allocates window time per filter

For a target with phase budgets, the forecast SHALL allocate its window in 10-frame rotations:
each active filter takes up to 10 frames per cycle, a filter leaves the rotation when its required
frames are collected, and the remaining time is offered to the other filters.

#### Scenario: Each filter gets its own allocation
- **WHEN** a target has Ha/OIII and SII/OIII phases
- **THEN** the forecast shows a separate booked time for each filter

#### Scenario: Completed filter leaves the rotation
- **WHEN** a filter's required frame count is reached inside the window
- **THEN** its remaining cycles go to the other filters

#### Scenario: Unused time is reported
- **WHEN** all phase budgets are completed before the window ends
- **THEN** the forecast reports the unallocated time instead of inventing more frames

### Requirement: Scheduling projects persist

Projects and their target lists SHALL survive application restarts, be reopened from the project
list, and remain available after a catalogue re-import.

#### Scenario: Returning from Projects keeps the target list
- **WHEN** the user opens the Projects screen and then returns to Target Selection
- **THEN** the active filters, search text, filtered result and Plan marks are unchanged

#### Scenario: Reopen a project
- **WHEN** a project is reopened in a later run
- **THEN** the same period, settings, targets and budgets are restored

#### Scenario: Project survives re-import
- **WHEN** the catalogue spreadsheet is re-imported
- **THEN** the project and its target list are still present

### Requirement: Project produces a Target Scheduler worksheet

The application SHALL render a selected project as a Target Scheduler hand-off worksheet with the
project settings, one target entry per project target and exposure-plan rows computed from the
stored phase budgets, and SHALL NOT write to the Target Scheduler database or any external program.

#### Scenario: Worksheet is rendered from the project
- **WHEN** the user requests the worksheet for a project with targets
- **THEN** the project, target and exposure-plan fields are shown for manual entry

#### Scenario: Budgets become desired counts
- **WHEN** a project target has a phase budget of 8 hours at 180-second frames
- **THEN** the worksheet shows 180 seconds and 160 desired frames

#### Scenario: Empty project has no worksheet
- **WHEN** the project has no targets
- **THEN** the worksheet is refused with a message

#### Scenario: No external data is changed
- **WHEN** a worksheet is produced
- **THEN** no file outside the application's own data directory is written

### Requirement: Worksheet carries Target Scheduler project settings

The worksheet SHALL state the project values Target Scheduler asks for: name, state, priority,
minimum time, minimum altitude, maximum altitude, use custom horizon, horizon offset, meridian
window, filter switch frequency, dither every and grader, using the plugin's field names, and SHALL
state the project period so the user knows when to activate it.

#### Scenario: Project settings come from the scheduling project
- **WHEN** the worksheet is rendered for a project with a 60-minute minimum window and 30° minimum altitude
- **THEN** it shows Minimum Time 60 and Minimum Altitude 30

#### Scenario: Period is stated
- **WHEN** the project runs from the first to the last day of a month
- **THEN** the worksheet states that period and that the TS project should be active for it

#### Scenario: Custom horizon is identified
- **WHEN** the project uses a horizon file
- **THEN** the worksheet says to enable Use Custom Horizon and names the file to configure

### Requirement: Target entries use Target Scheduler formats

Each project target SHALL be listed with its name, RA in hours/minutes/seconds, Dec in
degrees/minutes/seconds, rotation, ROI and active state, matching the plugin's target fields and
J2000 coordinates.

#### Scenario: Coordinates are ready to type
- **WHEN** a target with RA 05h 40m 59s and Dec -02° 27′ 30″ is listed
- **THEN** the worksheet shows those sexagesimal values

#### Scenario: Target without a budget is flagged
- **WHEN** a project target has no phase budget
- **THEN** it is listed with a clear note that no exposure plan can be suggested

### Requirement: Exposure-plan rows match Target Scheduler fields

For each phase with a budget the worksheet SHALL show the exposure template name, filter name,
exposure length in seconds and desired frame count derived from the project budget, and SHALL
report a phase that cannot produce at least one frame.

#### Scenario: Counts follow the budget
- **WHEN** a target has a 90-minute phase with 180-second frames
- **THEN** the worksheet shows 180 seconds and 30 desired frames

#### Scenario: Phase too short for a frame
- **WHEN** a phase budget is shorter than one frame
- **THEN** the phase is omitted and the shortfall is reported

#### Scenario: Filter mapping is shown
- **WHEN** a phase is mapped to a filter-wheel name
- **THEN** the worksheet shows that filter name in the exposure-plan row

### Requirement: Worksheet can be copied and exported

The worksheet SHALL be copyable to the clipboard and exportable as CSV, and the exported values
SHALL match what is displayed.

#### Scenario: Copy to clipboard
- **WHEN** the user copies the worksheet
- **THEN** the clipboard contains the project, target and exposure-plan rows as displayed

#### Scenario: CSV export
- **WHEN** the user exports the worksheet to a CSV file
- **THEN** the file contains the same rows and values

#### Scenario: Failed export leaves no file
- **WHEN** writing the CSV fails part-way
- **THEN** the user is told the export failed and no incomplete file remains

### Requirement: Worksheet states how the project will be executed

The worksheet SHALL state that a night timeline is a forecast, that Target Scheduler chooses the
actual order at runtime, and list the location and horizon file used so the user can confirm the
NINA profile matches.

#### Scenario: Execution note is present
- **WHEN** the worksheet is rendered
- **THEN** it states that Target Scheduler selects the runtime order

#### Scenario: Assumptions are listed
- **WHEN** the worksheet is rendered
- **THEN** it lists the latitude, longitude and horizon file used for the forecast
