# Spec Delta

## Purpose

Defines the local obstruction horizon, how it is loaded and interpolated, and the
obstruction-aware visibility and imaging windows used to decide when a target can actually be
imaged from the observatory.

## ADDED Requirements

### Requirement: Obstruction profile is loaded from a file

The application SHALL load a local horizon profile from a file containing azimuth/elevation
pairs, SHALL remember the selected profile file between runs, and SHALL report a malformed or
unreadable profile instead of continuing as if the site were unobstructed.

#### Scenario: Valid profile is accepted
- **WHEN** the user selects a profile file containing azimuth/elevation pairs
- **THEN** the profile is loaded and used for visibility calculations

#### Scenario: Selected profile is remembered
- **WHEN** the user selects a profile file and restarts the application
- **THEN** the same profile is still in effect without selecting it again

#### Scenario: Malformed profile is reported
- **WHEN** the selected file cannot be parsed as a horizon profile
- **THEN** the user is told which file failed and the previous valid profile remains in effect

### Requirement: Obstruction altitude is interpolated between profile points

For any azimuth the obstruction altitude SHALL be interpolated linearly between the two nearest
profile points, including across the north wrap-around between the last and first point.

#### Scenario: Azimuth between two points
- **WHEN** the obstruction profile lists (180°, 20°) and (200°, 30°)
- **THEN** the obstruction altitude at 190° is 25°

#### Scenario: Azimuth across north
- **WHEN** the profile's last point is at 350° and its first point is at 10°
- **THEN** an azimuth of 0° uses an interpolated value between those two points

#### Scenario: Azimuth on a profile point
- **WHEN** the requested azimuth equals a profile point
- **THEN** that point's elevation is used unchanged

### Requirement: Dark window follows a configurable twilight threshold

The dark window for a night SHALL be the interval in which the sun is below a configurable
twilight altitude, defaulting to -18°.

#### Scenario: Default astronomical darkness
- **WHEN** no twilight threshold has been configured
- **THEN** the dark window starts and ends when the sun crosses -18° altitude

#### Scenario: Configured threshold is used
- **WHEN** the user sets the twilight threshold to -12°
- **THEN** the dark window is computed from the sun crossing -12°

### Requirement: Visibility windows account for the local horizon

For a target and a night, the application SHALL report the contiguous intervals within the dark
window in which the target is above the interpolated obstruction altitude at its azimuth and
above the minimum imaging altitude.

#### Scenario: Target clears the obstruction all night
- **WHEN** a target's altitude stays above the obstruction profile and the minimum altitude for the whole dark window
- **THEN** a single visibility interval covering the dark window is reported

#### Scenario: Target is hidden and then revealed
- **WHEN** a target is behind the obstruction at the start of the night and clears it later
- **THEN** the reported interval starts when the target rises above the obstruction

#### Scenario: Target dips below the obstruction
- **WHEN** a target crosses the obstruction altitude twice in one night
- **THEN** two separate visibility intervals are reported

#### Scenario: Target never visible
- **WHEN** a target stays below the obstruction or the minimum altitude for the whole dark window
- **THEN** no visibility interval is reported for that night

### Requirement: Visibility results include duration and the optimal window

Each visibility interval SHALL include its start, end, duration in hours and peak altitude, and
the interval containing the target's transit SHALL be identified as the optimal imaging window.

#### Scenario: Duration above obstruction is reported
- **WHEN** a visibility interval runs from 20:15 to 03:45
- **THEN** its duration is reported as 7.5 hours

#### Scenario: Optimal window is the transit interval
- **WHEN** a target has two visibility intervals and its transit falls inside the later one
- **THEN** the later interval is reported as the optimal imaging window
