# Design

## Context

The `session-planning` change adds workbook profiles (`target_imaging_profiles`) and project
budgets. The workbook has 82 rows, of which 52 unique targets match the catalogue; the catalogue
holds 3,143 objects. Objects outside the workbook currently have no strategy.

Catalogue properties available in `Main`: object name, type (`object_type`), subtype (`subtype`),
classification, size in arcminutes, visual magnitude, **surface brightness (populated for about
1,180 objects)**, inclination (where present), rating and notes. The surface-brightness column is
misnamed `Dec. Range` in the imported SQLite schema because of a merged Excel header, but the
values are the object's mag/arcsec² figures. When it is missing, the design falls back to a
magnitude/size proxy with lower confidence.

Katalog workbook fields used or usable for balance: recommended filters, NB proportion, Ha/OIII
share, HDR guidance, NB/RGB frame lengths, NB/RGB integration, phase hours, rationale and session
notes. The visibility and frame-count columns are reference data, not budget inputs; the current
workbook leaves the proportion and Ha-share columns empty, so the importer can only use them when a
future version fills them.

## Goals / Non-Goals

**Goals**

- Give every catalogue object a defensible starting strategy with an explanation.
- Keep the workbook authoritative and never overwrite it.
- Produce values that map directly onto the existing project budgets and Target Scheduler worksheet.
- Make confidence and inputs visible so the user can judge a derived recommendation.

**Non-Goals**

- Matching the workbook's human judgement exactly.
- Sensor/FOV framing, mosaics or weather.
- Learning from acquired images in this version (a later extension).
- Replacing manual budgets for workbook targets.

## Decisions

### 1. Separate derived table, workbook precedence

Add `derived_strategies(object_name TEXT PRIMARY KEY, filters TEXT, ha_ratio REAL,
sii_ratio REAL, nb_frame_seconds INTEGER, nb_integration_hours REAL, rgb_frame_seconds INTEGER,
rgb_phase_minutes INTEGER, hdr_notes TEXT, confidence REAL, algorithm_version TEXT, explanation TEXT,
inputs_json TEXT, derived_at TEXT)`.

Repository lookup `get_effective_profile(name)` returns the workbook profile when present, else the
derived strategy, else `None`. `source` is `workbook`, `derived` or `none`. This avoids modifying
the workbook table and makes regeneration safe.

Alternatives: adding `origin` columns to `target_imaging_profiles` (couples curated and generated
data); overwriting empty workbook rows (loses provenance); computing on the fly only (no
persistence, no batch review).

### 2. Equipment and sky settings

New `[Imaging]` config defaults, mirrored in `app_settings`:

- `bortle = 6`
- `focal_length_mm = 456`
- `focal_ratio = 5.6`
- `camera = "ZWO ASI533MC Pro"` (colour)
- `pixel_size_um = 3.76`
- `read_noise_e = 1.5`
- `gain = 100`

Bortle and f-ratio drive the narrowband frame-length table; camera colour/mono drives whether
Ha/SII are separate filters or dual-band. Unknown values fall back to the defaults and are logged.

### 3. Object families and rule table

Normalize `object_type`, `subtype`, `classification` (lowercase, accent-insensitive) and map to one
family:

| Family | Signals | Filter strategy | NB split | RGB phase |
| --- | --- | --- | --- | --- |
| Emission/HII | emission, hii, wolf-rayet, bubble | Ha/OIII + SII/OIII | Ha 60–70% | 30–45 min |
| SNR | snr, supernova remnant | both | SII 40–50% | 30 min |
| Planetary nebula | planetary, pn | both, OIII-aware | Ha 55% | 20–30 min |
| Reflection nebula | reflection, vdb | UV/IR only | — | 30–45 min |
| Dark nebula | dark, barnard | UV/IR only | — | 30 min |
| Open cluster | open cluster, oc | UV/IR | — | 20–30 min short frames |
| Globular cluster | globular, gc | UV/IR | — | 20 min short frames |
| Galaxy | galaxy, gxy, group, pair | UV/IR | — | 45–60 min |
| Unknown | anything else | Ha/OIII + UV/IR | 50/50 | 30 min |

Rules are data (a table of matchers and outputs), not code branches, so they can be reviewed and
tuned without touching the engine.

### 4. Exposure model: budget and frame length

The budget is computed from a transparent exposure model, not from guessed "base hours" and not by
an LLM.

- **Sky background**: a Bortle table gives broadband sky surface brightness (mag/arcsec²) and an
  equivalent sky flux in electrons/second/pixel for the configured filter, focal ratio and pixel
  scale. The workbook's measured value (0.22 e⁻/s/px for dual-band at Bortle 6, f/5.6) is the
  calibration anchor; other values scale with aperture ratio squared, pixel scale squared and
  filter bandwidth.
- **Target brightness proxy**: use the catalogue surface brightness directly when present
  (`mu_V`, mag/arcsec²); otherwise compute `mu_V = magnitude + 2.5·log10(area_arcsec²)` from
  magnitude and size. For narrowband, apply a family-specific line-to-continuum factor
  (emission/SNR/planetary get a strong Ha or SII factor; reflection/dark/clusters/galaxies get
  none). This is the weakest input and lowers confidence explicitly. Galaxies therefore use their
  measured/local broadband surface brightness and do **not** receive narrowband phases by default.
- **Frame length (sky-limited)**: Glover criterion `t >= 10·RN² / F_sky`, clamped to the family
  table (120–300 s NB, 15–60 s RGB), with a bright-core/HDR override for objects such as M42, M8,
  M17, NGC 2024 and Alnitak/Trapezium.
- **Integration budget**: solve for the time that reaches a target SNR per pixel derived from the
  rating (5 → 30, 4 → 25, 3 → 20, 2 → 15, 1 → 12):
  `T = k_family · (F_target + F_sky) / F_target²`, including read noise in the per-frame SNR.
  `k_family` is calibrated against the 52 workbook targets so the model reproduces the curated
  budgets within the validation tolerance. Clamp NB to 2–20 h and RGB to 20–60 min.
- **Limitations are explicit**: the catalogue has no per-band emission-line flux, so the NB target
  brightness is inferred. The result carries confidence and an explanation, and is always
  overridden by a workbook profile.
- **Confidence**: 0.85 for a clear family with magnitude and size, 0.7 with one missing input, 0.4
  for unknown type, 0.6 for a group/mosaic, and reduced by one step when the NB brightness is
  inferred only from type/size.
- **Explanation**: one paragraph naming the family, the deciding signals, the sky/flux assumptions,
  the resulting frame length and budget, e.g. "Emission nebula, 45′ and rated 5; Bortle 6 at f/5.6
  → 180 s; modelled Ha surface brightness → 6 h at SNR 30; SII share 40% for SNR type."

### 4a. Where target information comes from

| Source | Data | Use | Coverage / limits |
| --- | --- | --- | --- |
| Local `Main` | type, subtype, class, size, visual magnitude, surface brightness, inclination, rating, notes | default inputs; surface brightness is used directly when present | ~3,143 objects; surface brightness for ~1,180 |
| Katalog workbook | filters, HDR, frame lengths, integration, phase hours, RGB, rationale | curated strategy, always wins | 52 matched objects; proportion columns currently empty |
| SIMBAD | object type, identifiers, coordinates, V/B fluxes, dimensions | fill missing type/size when the local record is ambiguous | no surface brightness for most extended objects; no per-line fluxes |
| NED | galaxy magnitudes, diameters, redshift, inclination | galaxy size/brightness cross-check | galaxies only |
| HyperLEDA | galaxy `mu_e`/`mu_0`, diameter, inclination | galaxy surface photometry when local surface brightness is missing | galaxies only |
| Hα surveys (IPHAS/VPHAS+/SHS, via VizieR) | Hα flux/emission measure | optional narrowband brightness refinement | partial sky coverage; later phase |
| User's Target Scheduler history | sky background, star HFR, actual counts | future calibration of real conditions | read-only, separate feature |

All external lookups are read-only, opt-in, cached with a timestamp, and fall back to local data.
No external source is required for the feature to work. No source provides universal Hα/OIII/SII
fluxes, so the filter balance cannot be made exact from public data alone.

Implementation notes: enrichment lives in `src/planning/enrichment.py`, is disabled by default
(`Imaging.enrichment_enabled`), uses a bounded HTTP timeout and a JSON cache under `data/`. SIMBAD
is queried through the TAP mirror (Harvard/IDIA/Strasbourg fallback), NED through its TAP
`objdir`, and HyperLEDA through its object page. Local catalogue values always win; the merged
record is stored in the derived strategy's inputs and the source is named in its notes.

### 4b. Filter balance policy

- If the workbook has phase hours, use them.
- Else use the workbook's proportion/Ha-share columns when populated.
- Else use family defaults: Ha-first for HII, SII-heavy for SNR, OIII-aware for planetary nebulae,
  50/50 for unknown.
- RGB stars are always included; the phase length scales with family and brightness (20–60 min).
- Galaxies, reflection nebulae, dark nebulae and clusters are **broadband only** by default; no
  narrowband split is invented.
- External Hα/SII measurements may refine the split only when a calibrated value is available;
  otherwise the family default and its confidence are used.

### 4c. LLM policy

No LLM is used to invent numbers. An LLM could later help classify ambiguous free-text types or
notes, but its output would be treated as a classification hint with a deterministic fallback and
no network dependency in the default path. Budgets, frames and filters remain rule/model outputs so
they are reproducible and testable.


### 5. Batch derivation and application

`derive_for_targets(project, force=False)`:

- Selects project targets without a workbook profile and, unless `force`, without a derived
  strategy.
- Derives all strategies first, then writes them in one transaction.
- Returns counts `derived`, `skipped_workbook`, `skipped_existing`, `unclassified`.
- Never changes `project_target_phases`. Applying a derived strategy is a separate action with a
  preview dialog, which fills phase budgets from the derived minutes/frames.

### 6. UI

- Project target table gains a source badge: `workbook`, `derived (72%)`, `manual` or `none`.
- "Derive strategies" button on the project screen with a preview of what will be derived.
- Double-click target details shows source, explanation, confidence and inputs, in addition to the
  existing filter/budget information.
- Derived rows use a subtle italic or muted style so they are distinguishable from curated values.

### 7. Validation against the workbook

Build an offline comparison (a test/CLI report, not shipped UI) that derives strategies for the 52
workbook-matched objects and compares:

- family/filter class (broadband vs narrowband; HOO vs SHO),
- SII presence,
- NB frame length within one table step,
- NB budget within ±3 h.

Acceptance: ≥70% family match and ≥50% exact filter-class match; disagreements are reviewed and the
rule table tuned before release. The workbook remains authoritative, so mismatches only affect
objects the workbook does not cover.

## Risks / Trade-offs

- **Heuristics are weaker than the curated workbook** -> workbook precedence, confidence, editable
  budgets and a visible explanation. The feature is a starting point, not an oracle.
- **Catalogue type strings are inconsistent** -> normalized family matchers with a documented
  fallback and an unclassified report from the batch run.
- **Missing magnitude/surface brightness** -> size/rating fallback and lower confidence.
- **Equipment changes make old derivations stale** -> store `inputs_json` and
  `algorithm_version`; offer explicit regeneration rather than silently changing values.
- **User trusts a derived budget blindly** -> show confidence and explanation, and keep application
  to budgets an explicit preview step.
