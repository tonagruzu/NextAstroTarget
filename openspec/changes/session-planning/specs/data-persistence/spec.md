# Spec Delta

## ADDED Requirements

### Requirement: Catalogue refresh preserves planning state

Re-importing the catalogue spreadsheet SHALL NOT remove session-candidate marks, scheduling
projects or imported imaging profiles.

#### Scenario: Marks survive a re-import
- **WHEN** the user re-imports the spreadsheet after marking targets as session candidates
- **THEN** the same targets are still marked and still available to the project screen

#### Scenario: Projects survive a re-import
- **WHEN** the user re-imports the spreadsheet with at least one scheduling project
- **THEN** the project still opens with its settings, targets and budgets intact

#### Scenario: Imported profiles survive a re-import
- **WHEN** the user re-imports the catalogue spreadsheet after importing a strategy workbook
- **THEN** the stored imaging profiles are still attached to their targets
