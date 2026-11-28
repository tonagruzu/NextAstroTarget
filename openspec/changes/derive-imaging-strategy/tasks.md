# Tasks

## 1. Settings and data model

- [x] 1.1 Add `[Imaging]` defaults (`bortle`, `focal_length_mm`, `focal_ratio`, `camera`, `pixel_size_um`, `read_noise_e`, `gain`) to `config/config.ini` and `PlanningSettings`; verify a test that missing keys fall back to the documented defaults
- [x] 1.2 Add `derived_strategies` to the planning schema with the fields in the design and a repository round-trip; verify idempotent schema creation and read/write tests
- [x] 1.3 Add `get_effective_profile(name)` returning workbook first, derived second and `None` otherwise; verify precedence tests with all three combinations

## 2. Derivation engine

- [x] 2.1 Implement family classification from type/subtype/classification, including accent/case normalization and an `unknown` fallback; verify table-driven tests for emission, SNR, planetary, reflection, dark, open cluster, globular, galaxy and unknown
- [x] 2.2 Implement filter selection and Ha/SII proportions per family; verify that broadband families get no narrowband phases and SNR/HII get the documented splits
- [x] 2.3 Implement the Bortle sky-background table and the physical integration model (sky flux, catalogue surface brightness when present, magnitude/size proxy otherwise, desired SNR by rating, family calibration constant), with clamps and rounding; verify that darker skies and brighter targets reduce the budget, values stay in range, and the model reproduces the workbook anchor
- [x] 2.4 Implement the Glover sky-limited frame length and family overrides (including bright-core HDR detection) for Bortle/f-ratio combinations; verify table cases for Bortle 4/6/8 and bright versus faint objects
- [x] 2.5 Implement confidence, explanation and `inputs_json`; verify low confidence for unknown types and for targets whose narrowband brightness is inferred only from type/size
- [x] 2.6 Add optional read-only catalogue enrichment behind an off-by-default setting: SIMBAD (type, IDs, dimensions, fluxes), NED and HyperLEDA (galaxy surface photometry), with local cache, timeout, and fallback to local data; verify cache reuse and that a failed request still derives a strategy with a warning

## 3. Batch and application

- [x] 3.1 Implement `derive_for_targets(project, force=False)` selecting only targets without workbook profiles (and without derived strategies unless forced), writing in one transaction; verify counts and that project budgets are untouched
- [x] 3.2 Add a preview that lists targets to derive with family, confidence and proposed values; verify cancelling writes nothing
- [x] 3.3 Add "apply to budgets" that fills `project_target_phases` from a derived strategy after confirmation; verify frame counts and that manual budgets can still be edited

## 4. UI

- [x] 4.1 Add a source column/badge to the project target table (`workbook`, `derived (nn%)`, `manual`, `none`) and style derived rows distinctly; verify with mixed projects
- [x] 4.2 Add the "Use recommended budgets" action (deriving a strategy when absent) and remove redundant derive/apply buttons; verify the summary reports derived/skipped/unclassified counts
- [x] 4.3 Extend the target details dialog with source, explanation, confidence and inputs; verify a workbook target, a derived target and an unclassified target
- [x] 4.4 Add the strategy source and confidence to the Target Scheduler worksheet; verify a project with workbook and derived targets

## 5. Validation and documentation

- [x] 5.1 Build an offline comparison against the 52 workbook-matched targets and record family/filter match rates, frame and budget deviations; verify the acceptance thresholds (≥70% family, ≥50% filter class)
- [x] 5.2 Tune the rule table based on the comparison and rerun it; verify the report improves or the remaining differences are documented
- [x] 5.3 Document the derivation rules, assumptions, confidence and how to regenerate in the README/user help; verify the documented defaults match `config.ini`
- [x] 5.4 Add an end-to-end test: project with one workbook target and one unprofiled target, derive, preview, apply, forecast and worksheet; verify the workbook target is unchanged and the derived target uses the new budgets

## Workflow follow-up

- Archive `derive-imaging-strategy` after implementation and review; archive `session-planning` first if its specs are not yet in the main specs.
