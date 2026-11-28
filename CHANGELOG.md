# Changelog

All notable changes to NextAstroTarget will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Planned
- Observatory location management
- Weather integration and cloud cover data
- Equipment compatibility checking
- Web-based interface

## [2.3.0] - 2026-11-28

### Added
- Optional, off-by-default **online enrichment** from SIMBAD, NED and HyperLEDA, with a local
  timestamped cache, bounded timeout and fallback to local catalogue data. Enable it with the
  **Online enrichment** checkbox on the Projects screen or `enrichment_enabled` in `config.ini`.

### Fixed
- Returning from Projects to Target Selection now keeps the active filters, search text, filtered
  result and Plan marks instead of rebuilding the list in its default state.

### Changed
- Projects screen is more compact: the project details form is shorter, the project list is wider
  and no longer needs a horizontal scrollbar, and the forecast columns use their full labels.
- The Night forecast panel is narrower and its **Target** column is capped, so it no longer
  stretches across the window. The **Target strategy** details now sit outside the forecast panel
  and fill the free space to its right.
- The obsolete **Heart** column was removed from the target list and its matching button was retired
  from the object detail dialog; the **Plan** checkbox is now the single session marker.
- Consolidated the project-target actions to **Add marked targets**, **Remove**, **Edit budgets**
  and **Use recommended budgets**. Strategy details, reordering and component expansion are now in
  the target table's right-click menu.
- Unified panel names on the Projects screen: **Projects**, **Project details**, **Project
  targets** and **Night forecast**.

## [2.2.5] - 2026-11-27

### Changed
- Project targets now have separate **Ha/OIII (h)**, **SII/OIII (h)** and **UV/IR (min)** columns
  instead of packing the split into one "NB proportion" cell.
- Night forecast has separate **Ha/OIII**, **SII/OIII** and **UV/IR** time columns. Time is
  allocated in 10-frame rotations; a filter leaves the rotation when its required frames are
  collected and the remaining cycles go to the others. Unallocated time is reported.

## [2.2.4] - 2026-11-27

### Fixed
- The Katalog workbook keeps `Proporcja NB` and `Udział Ha/OIII` as formulas with no cached
  values. The importer now evaluates the ratio text and computes Ha/SII hours from the total NB
  integration, so SII-heavy targets get the intended larger share instead of 50/50.
- Formula rows such as the workbook summary are no longer imported as bogus targets.
- Added **Apply profile budgets** to refresh an existing project target's phases from the current
  workbook/derived proportion without removing and re-adding it.

## [2.2.3] - 2026-11-27

### Added
- Galaxies added to a project automatically receive an RGB/UV-IR derived strategy and budget.
- Large-region fallback: an object without a workbook row (e.g. Cygnus Loop) takes the nearest
  same-family component's workbook profile, marked as `region NGC …`.
- "Expand to components" action replaces a large region with its workbook-profiled components
  (Cygnus Loop → NGC 6960 / NGC 6992 / NGC 6995).

## [2.2.2] - 2026-11-27

### Changed
- `Edit budgets` is now a clear table with Integration (hours), Frame length (s) and a live Frames
  column, an explanatory header and a live total (narrowband vs RGB).
- Night forecast no longer stretches the filter column. "Phase" is renamed to "Filter"; the freed
  width is used by a **Selected target strategy** panel showing filters, split, RGB, HDR, source
  and rationale for the selected row.

## [2.2.1] - 2026-11-27

### Fixed
- `Edit budgets` crashed because `QFormLayout` was no longer imported after the project form
  was converted to a grid layout.

## [2.2.0] - 2026-11-27

### Added
- Derived imaging strategies for targets without a workbook profile, using catalogue type, size,
  visual magnitude, surface brightness, rating and the configured Bortle/equipment assumptions.
- Galaxy fallback: broadband UV/IR-only strategy with an RGB star budget, no invented narrowband
  phases.
- "Derive strategies" and "Apply derived budgets" actions on the Projects screen.
- Source badge (`workbook`, `derived nn%`, `none`) and confidence/explanation in target details.
- Worksheet records whether each target's strategy is workbook or derived.

### Changed
- Dark nebulae are treated as Ha/OIII plus SII/OIII candidates when an emission background is
  likely, matching the curated Horsehead row.
- Derived strategies are stored separately and never overwrite workbook profiles.

## [2.1.3] - 2026-11-27

### Changed
- "Slot duration" is now labelled **Minimum window** and is used as the minimum continuous
  horizon-derived window a target must offer to be included.
- Night forecast Start/End now show the actual horizon-gated window of opportunity; targets may
  overlap because they are opportunities, not fixed slots.
- Forecast table reports window duration in hours instead of a fixed minute count.

## [2.1.2] - 2026-11-27

### Added
- Project target table shows recommended filters, NB proportion, RGB star phase, HDR guidance
  (mandatory HDR highlighted) and a wide description/strategy column.
- Import stores the workbook's HDR guidance and proportion columns for future refined data.
- Worksheet includes RGB (stars), HDR and frame lengths per target.

### Changed
- Project target column widths are fixed per content type; the description column takes the
  remaining width instead of one short column consuming most of the panel.

## [2.1.1] - 2026-11-27

### Changed
- Projects screen uses the full window, hiding the target controls while planning.
- Compact two-column project form; no whole-page scrolling.
- Project target table shows recommended filters, Ha/SII split, UV/IR phase and budget.
- Forecast table gives its width to the target/phase columns instead of one stretched column.
- "Add marked to project" from the target page and a "Marked: N" counter with quick clear.

### Fixed
- Adding targets with workbook strategies failed because a phase mapping was iterated as strings.

## [2.1.0] - 2026-11-27

### Added
- Scheduling projects covering a period (e.g. one month) with target lists and per-filter
  exposure budgets, stored in SQLite and preserved across catalogue re-imports.
- Obstruction-aware horizon parsing and visibility windows using `Matarnia_Horizon.hrz`.
- Strategy workbook import (filter recommendation, frame length, integration budget).
- Night forecast with a dark window, horizon and moon constraints, and unscheduled reasons.
- Target Scheduler hand-off worksheet with TS-formatted RA/Dec, exposure plans and clipboard/CSV export.
- "Plan" marker in the target list with bulk marking actions.
- Scheduling Projects screen with project CRUD, target budgets and forecast.

### Fixed
- Azimuth from `calculate_altitude_azimuth` was 180° off, which would have applied the horizon to
  the wrong direction.
- Visibility boundary refinement could start intervals minutes early.

## [2.0.3] - 2026-11-20

### Added
- Object preview images, extracted from the spreadsheet's embedded photographs, shown in the
  object detail view with the sky-survey image (`hips2fits`) as fallback.
- "Open on Astrobin" action, which opens the author's full image page in the default browser.
- `object_media` table storing each object's preview path and Astrobin URL.

### Changed
- Version bumped to 2.0.3.

### Fixed
- Object detail dialog no longer raises `NameError` (`ra_deg`/`dec_deg` undefined) after the
  image-section refactor.

## [2.0.2] - 2026-11-19

### Added
- Desktop shortcut management: on first run the packaged application offers to create a desktop
  shortcut to itself, remembers the answer, and re-points an existing shortcut when the executable
  has moved. The shortcut uses the executable's embedded icon and its own folder as working
  directory.

### Changed
- Version bumped to 2.0.2.

## [2.0.1] - 2026-11-19

### Fixed
- Packaged executable crashed on startup, before logging initialised. `build_exe.spec`
  excluded `pandas` and `numpy`, but `main_pyside6.py` → `DatabaseManager` imports `pandas`.
  Both are no longer excluded.
- Packaged executable started with an empty catalogue: the spec bundled a non-existent
  `targets.db` instead of the real `data/astro_targets.db`. It now bundles the correct
  database (3143 rows in `Main`).
- Application icon was missing at runtime because `assets/` was not bundled. Added.

### Changed
- Version is now read from a single place. The `User-Agent` strings in `image_service`,
  `weather_service`, `location_service` and `pyside6_weather_widget` previously hard-coded
  `1.1.0` or `2.0.0`; they now derive from `src.__version__`.

### Known issues
- The packaged app resolves `data/` and `logs/` inside the PyInstaller temporary
  directory, so anything written at runtime (observatory config, persistent settings,
  logs) is lost when the executable exits. The catalogue is re-extracted from the bundle
  on every launch. This needs a persistent per-user data directory.

## [1.1.0] - 2025-11-01

### Added - Enhanced User Interface Implementation
- **Comprehensive UI Overhaul** per UserInterface.md specifications
  - 10 specialized interface sections matching professional astronomy software
  - Enhanced main window with timing/location, sun/moon data, and filtering controls
  - Professional spreadsheet-like object data display

- **Real-time Astronomical Calculations**
  - Accurate sun/moon position calculations with proper astronomical algorithms
  - Moon phase calculations with graphical display
  - Real-time altitude tracking over 6-hour periods
  - Transit time calculations for all objects
  - Moon separation calculations for imaging planning

- **Advanced Filtering System**
  - Declination range filtering with min/max controls
  - Size range filtering for object dimensions
  - Rating-based filtering (5-star to 3-star targets)
  - Catalog filtering (Messier, NGC, IC, etc.)
  - Object type filtering (Galaxies, Nebulae, Clusters, Planetary Nebulae)
  - Color-coded filter buttons matching UI specifications

- **Interactive Time Controls**
  - Date/time spinboxes with month, day, year, hour, minute controls
  - "Now" button for current time selection
  - "Sunset" button for automatic sunset time calculation
  - GMT offset and DST handling
  - Observatory location input (latitude, longitude, elevation)

- **Enhanced Object Data Display**
  - 20+ columns of comprehensive object information
  - Real-time calculated columns (altitude, transit, moon data)
  - Context menus with object details, coordinate copying
  - Sortable columns by name, altitude, magnitude, rating
  - Object detail popups with full astronomical information

- **Database Integration Improvements**
  - Successfully processed 3,134 objects from Imm Deep Sky Compendium
  - Intelligent Excel structure mapping to database columns
  - Header row filtering and data validation
  - Cross-referenced catalog support (Messier, NGC, IC designations)

### Technical Enhancements
- **New Core Components**
  - `astronomical_calculations.py`: Professional-grade astronomical algorithms
  - `enhanced_main_window.py`: Comprehensive UI matching specifications
  - `enhanced_target_selection_gui.py`: Advanced object browser with real-time data
  
- **Performance Optimizations**
  - Background thread for real-time calculations
  - Efficient data filtering and display updates
  - Proper pandas DataFrame handling for large datasets
  - Memory-efficient coordinate conversion algorithms

### User Experience Improvements
- **Professional Interface Design**
  - Multiple tabbed sections with labeled frames
  - Color-coded controls (blue filters, green size, red ratings)
  - Responsive scrollable interface handling thousands of objects
  - Consistent styling matching astronomy software standards

- **Interactive Features**
  - Double-click for object details
  - Right-click context menus
  - Coordinate copying to clipboard
  - Alphabetical and transit time sorting options
  - Real-time status updates and progress indicators

## [1.0.0] - 2025-11-01

### Added
- Initial release of NextAstroTarget astrophotography target selection application
- **Database Management**
  - Excel file import with automatic SQLite conversion
  - Progress tracking during database initialization
  - Robust error handling for malformed data
  - Column name sanitization for SQL compatibility
  - Automatic index creation for better performance

- **Target Selection Interface**
  - Advanced search and filtering by name, type, constellation, magnitude
  - Random target discovery feature
  - Tabbed interface for search, browse, and database info
  - Real-time target details display
  - Search results with sortable columns

- **Astronomical Calculations**
  - Coordinate conversion (RA/Dec string formats to decimal degrees)
  - Local sidereal time calculations
  - Altitude and azimuth calculations
  - Airmass calculations
  - Target visibility scoring algorithms

- **User Interface**
  - Clean, modern tkinter-based GUI
  - Smart application flow (database check → init or target selection)
  - Progress bars with real-time status updates
  - Error dialogs with user-friendly messages
  - Navigation menu between different screens

- **Installation & Setup**
  - Windows batch installer (`install.bat`)
  - PowerShell installer (`install.ps1`) with enhanced features
  - Automated desktop shortcut creation
  - Start Menu integration
  - Uninstaller script
  - Dependency management via requirements.txt

- **Architecture & Quality**
  - Modular package structure for easy maintenance
  - Comprehensive logging system with rotation
  - Custom exception classes for different error types
  - Configuration management via INI files
  - Thread-safe database operations
  - Graceful error recovery

- **Documentation**
  - Complete README with installation and usage guides
  - Contributing guidelines for developers
  - GitHub issue templates for bugs and features
  - MIT license
  - Code documentation with docstrings

- **Development Support**
  - Git repository with proper .gitignore
  - GitHub integration ready
  - Version tagging system
  - Release preparation scripts

### Technical Details
- **Platform**: Windows 10/11 (64-bit recommended)
- **Python**: 3.8+ required
- **Dependencies**: pandas, openpyxl, Pillow, requests, astropy (optional)
- **Database**: SQLite for local storage
- **GUI Framework**: tkinter (built-in)
- **Architecture**: Modular MVC-style design

### Known Issues
- None reported in initial release

### Migration Notes
- This is the initial release, no migration required

---

## Version History Summary

- **v1.0.0**: Initial release with full astrophotography target selection functionality
- **Future**: Enhanced features and web interface planned

## Support

For issues, feature requests, or contributions:
- **GitHub Issues**: [Report bugs or request features](https://github.com/yourusername/NextAstroTarget/issues)
- **Discussions**: [Ask questions or discuss ideas](https://github.com/yourusername/NextAstroTarget/discussions)
- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines