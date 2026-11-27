# Proposal

## Why

The strategy workbook covers 82 selected targets, while the catalogue contains more than 3,000.
For every other object the planner currently has no filter recommendation, frame length or
integration budget, so a project target can only be estimated by hand. The application should be
able to derive a reasonable, explained strategy from the object's own catalogue properties and the
user's equipment/sky conditions, while keeping the curated workbook authoritative.

## What Changes

- **Equipment and sky profile**: store Bortle class, focal length/ratio, camera and read-noise
  assumptions used by the derivation (defaults match the workbook's 456 mm f/5.6, ASI533MC,
  Bortle 6 setup).
- **Rule-based strategy derivation**: derive recommended filters, proportions, frame lengths,
  integration budget, RGB star phase and HDR guidance from object type/subtype, size, magnitude and
  rating using a transparent sky-background/exposure model — no LLM-generated numbers.
- **Optional data enrichment**: an off-by-default, read-only SIMBAD/NED lookup can fill missing
  type, size or galaxy surface photometry; local catalogue data remains the default and the
  fallback.
- **Separate storage with provenance**: derived strategies live in their own table with an
  algorithm version, confidence and explanation; they are never written over workbook profiles.
- **Effective strategy lookup**: the UI and worksheet use the workbook profile when present,
  otherwise the derived strategy.
- **Batch derivation**: a project action derives strategies for targets without a workbook profile,
  with a preview and a per-target confidence/explanation.
- **Validation against the workbook**: the rule engine is compared with the 52 matched workbook
  targets; deviations are reported and the rules tuned before release.
- Non-breaking: no workbook data is modified, and manual budgets remain editable.

## Capabilities

### New Capabilities

- `strategy-derivation`: equipment/sky assumptions, rule-based derivation, provenance and
  confidence, batch derivation and effective-strategy precedence.

### Modified Capabilities

- None. Workbook profile behavior is unchanged; precedence is defined inside the new capability.

## Impact

- New module `src/planning/strategy_derivation.py` and a repository table `derived_strategies`.
- Repository lookup for the effective profile (workbook first, derived second).
- Scheduling Projects UI: source badge, "Derive strategies" action, preview/details dialog.
- New `[Imaging]` settings (Bortle, focal ratio, camera, read noise, filter set).
- Worksheet: show the strategy source and derived recommendation.
- Tests: rule families, budget/frame monotonicity, confidence, precedence, batch behavior, and a
  comparison report against the workbook.
