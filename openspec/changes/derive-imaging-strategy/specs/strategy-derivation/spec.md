# Spec Delta

## Purpose

Derives an explained imaging strategy for catalogue objects that have no curated workbook profile,
using object properties and the user's equipment and sky conditions, without overriding curated
data.

## ADDED Requirements

### Requirement: Equipment and sky assumptions are configured

The application SHALL store the Bortle class, focal length, focal ratio, camera model, pixel size,
read noise and filter set used for strategy derivation, with defaults matching the user's current
setup, and SHALL remember changes between runs.

#### Scenario: Defaults match the current rig
- **WHEN** the application has no saved derivation settings
- **THEN** Bortle 6, 456 mm focal length, f/5.6, ASI533MC and a colour-camera filter set are used

#### Scenario: Changed assumptions affect new derivations
- **WHEN** the user changes the Bortle class and derives a strategy
- **THEN** the new strategy uses the changed value while existing derived strategies are unchanged

### Requirement: Strategy is derived from catalogue properties

For a catalogue object without a workbook profile, the application SHALL derive a strategy from its
type, subtype, class, apparent size, magnitude and rating, and SHALL return recommended filters,
Ha/SII proportions, frame lengths, integration budget, RGB star phase and HDR guidance.

#### Scenario: Emission nebula gets narrowband
- **WHEN** an object is an emission nebula or supernova remnant
- **THEN** its derived strategy recommends Ha/OIII and, where the type warrants it, SII/OIII

#### Scenario: Cluster or galaxy gets broadband
- **WHEN** an object is an open cluster, globular cluster or galaxy
- **THEN** its derived strategy recommends UV/IR broadband imaging rather than narrowband

#### Scenario: Unknown type is conservative
- **WHEN** the object type cannot be classified
- **THEN** a Ha/OIII plus UV/IR fallback is derived with low confidence and an explanation

#### Scenario: Bright core gets HDR guidance
- **WHEN** an object is a very bright nebula core such as M42, M8 or M17
- **THEN** the strategy includes a short-frame HDR suggestion alongside the main exposure plan

### Requirement: Budget and frame length follow an exposure model

The application SHALL derive frame length from sky background and read noise and integration time
from a target brightness proxy and desired SNR, SHALL record the assumptions used, and SHALL lower
confidence when narrowband brightness can only be inferred from type and size.

#### Scenario: Sky background drives frame length
- **WHEN** a target is derived for Bortle 6 at f/5.6
- **THEN** the frame length reflects the modelled sky flux and read noise rather than a fixed constant

#### Scenario: Brighter target needs less integration
- **WHEN** two targets share a family and rating but one has a higher surface-brightness proxy
- **THEN** the brighter target receives the shorter integration budget

#### Scenario: Inferred narrowband brightness is flagged
- **WHEN** the catalogue has no per-band flux and the narrowband budget is inferred from type/size
- **THEN** the strategy is marked with reduced confidence and the assumption is stated in its explanation

#### Scenario: Changed sky conditions affect new derivations
- **WHEN** the user changes the Bortle class and re-derives
- **THEN** the new frame length and budget use the new sky background

### Requirement: Derived strategy is explained and marked with confidence

Each derived strategy SHALL record the inputs used, an explanation of the choice and a confidence
value, and the UI SHALL show both the explanation and the confidence.

#### Scenario: Explanation is available
- **WHEN** the user opens a target with a derived strategy
- **THEN** the dialog lists the type, size, magnitude and rule outcome that produced it

#### Scenario: Low confidence is visible
- **WHEN** a strategy is derived for an unclassified object
- **THEN** the target is marked as low confidence rather than presented as certain

### Requirement: Optional catalogue enrichment is opt-in and cached

The application SHALL be able to fill missing object characteristics from public read-only catalogues
(SIMBAD, NED and HyperLEDA) when the user explicitly enables enrichment. It SHALL cache successful
lookups locally with a timestamp, use a bounded timeout and fall back to local data on any failure.

#### Scenario: Enrichment is off by default
- **WHEN** the application is installed or no setting has been changed
- **THEN** derivation uses on-disk catalogue data and makes no network request

#### Scenario: Enrichment fills only missing fields
- **WHEN** enrichment is enabled and a service supplies a size or classification that the local row lacks
- **THEN** the derived strategy uses the supplied value while local values always win where present

#### Scenario: Cached lookup avoids the network
- **WHEN** the same object is derived again within the cache lifetime
- **THEN** the stored result is reused without contacting the service

#### Scenario: Network failure still derives
- **WHEN** a service times out or returns an error
- **THEN** the strategy is still derived from local data and the failure is logged as a warning

### Requirement: Curated workbook profiles take precedence

The effective strategy for a target SHALL be the workbook profile when one exists, and only
otherwise the derived strategy; deriving SHALL NOT overwrite a workbook profile.

#### Scenario: Workbook wins
- **WHEN** a target has both a workbook profile and a derived strategy
- **THEN** the workbook values are used by the UI and worksheet

#### Scenario: Derivation leaves the workbook alone
- **WHEN** the user derives strategies for a project containing workbook targets
- **THEN** the workbook profiles are unchanged

### Requirement: Strategies can be derived in batch for a project

The application SHALL derive missing strategies as part of the recommended-budget action for the
project targets that have neither a workbook profile nor a derived strategy, SHALL report how many
were derived, skipped or unclassified in the preview, and SHALL only write strategies and budgets
after confirmation.

#### Scenario: Batch fills only gaps
- **WHEN** the user chooses "Use recommended budgets" on a project with mixed coverage
- **THEN** only targets without a workbook profile receive a derived strategy

#### Scenario: Existing derived strategies are kept
- **WHEN** a derived strategy already exists
- **THEN** it is reused unless the user explicitly chooses to regenerate

#### Scenario: Budgets stay manual
- **WHEN** the preview is cancelled
- **THEN** no derived strategy or phase budget is written

### Requirement: Derived recommendation can be applied to budgets

The user SHALL be able to apply a derived strategy's phase budgets to a project target, previewing
the resulting values first.

#### Scenario: Apply fills the phase budgets
- **WHEN** the user applies a derived strategy with Ha and UV/IR phases
- **THEN** the target's phase budgets match the derived minutes and frame lengths

#### Scenario: Preview does not change the project
- **WHEN** the preview is opened and cancelled
- **THEN** the target's stored budgets are unchanged

### Requirement: Worksheet identifies the strategy source

The Target Scheduler worksheet SHALL state whether each target's strategy came from the workbook,
from derivation or is manual, and SHALL show the derived confidence.

#### Scenario: Source is shown
- **WHEN** a project target uses a derived strategy
- **THEN** the worksheet marks it as derived with its confidence
