# Spec Delta

## Purpose

Stores each target's imaging strategy — recommended filters, narrowband frame length,
integration budget and RGB star phase — so a project can state how an object should be imaged, not
only when it is visible.

## ADDED Requirements

### Requirement: Strategy workbook can be imported

The application SHALL import per-target imaging strategy from a strategy workbook selected by
the user, storing one profile per target, and SHALL report an unreadable or unrecognised
workbook without changing stored profiles.

#### Scenario: Import stores profiles
- **WHEN** the user imports a strategy workbook containing per-target rows
- **THEN** a stored imaging profile exists for each imported target

#### Scenario: Re-import replaces previous profiles
- **WHEN** the user imports a workbook twice
- **THEN** each target has exactly one profile, reflecting the latest import

#### Scenario: Unreadable workbook changes nothing
- **WHEN** the selected workbook cannot be read or lacks the expected columns
- **THEN** the user is shown an error and the previously imported profiles are still available

### Requirement: Profiles are matched to catalogue targets

Imported rows SHALL be matched to catalogue targets by designation and name, and rows that match
no catalogue target SHALL be reported rather than attached to an unrelated target.

#### Scenario: Row matches by designation
- **WHEN** an imported row's designation matches a catalogue object's designation
- **THEN** the profile is attached to that object

#### Scenario: Unmatched rows are counted
- **WHEN** an import contains rows with no matching catalogue object
- **THEN** the import result reports how many rows were not matched

### Requirement: Profiles are visible wherever a target is shown

For a target with a stored profile, its recommended filters, narrowband frame length,
integration budget and RGB star phase SHALL be available to the target list, the project budgets
and the worksheet; a target without a profile SHALL be shown as having no strategy rather than
failing.

#### Scenario: Profile shown for a project target
- **WHEN** a project target has a stored profile
- **THEN** its default budgets and the worksheet show the recommended filters and frame length

#### Scenario: Target without profile
- **WHEN** a target has no stored profile
- **THEN** it remains usable and is shown without a filter recommendation
