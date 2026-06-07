# Agent Guide — eagle-to-kicad Migration Tools

## Project Overview

Two Python scripts that migrate **Autodesk EAGLE** libraries (`.lbr`) and projects into **KiCad** (v7+, tested with v10), preserving custom attributes (MPN, tolerance, voltage rating) and technology variants that KiCad's built-in importers discard.

## Repository Structure

```
├── eagle_kicad_library.py    # Library migration (943 lines)
├── eagle_kicad_project.py    # Project/schematic remapping (508 lines)
├── README.md                 # Full workflow documentation
├── LICENSE                   # MIT License
└── .gitignore
```

## Key Files

### `eagle_kicad_library.py`
- **Classes**: `EagleTechnology`, `EagleDevice` (dataclasses), `EagleLibraryParser`, `KiCADSymbolUpdater`, `MigrationOrchestrator`
- **Entry**: `main()` via argparse; supports single file or `--batch` mode
- **Key operations**: parse `.lbr` XML → extract technology attributes → create derived variant symbols in `.kicad_sym` → add properties → normalize footprint nicknames via `fp-lib-table`
- **Exports** (used by `eagle_kicad_project.py`): `KiCADSymbolUpdater`, `parse_lib_table`, `find_global_lib_table`

### `eagle_kicad_project.py`
- **Classes**: `Resolver`, `Report`
- **Entry**: `main()` via argparse
- **Import**: uses `from eagle_kicad_library import (KiCADSymbolUpdater, parse_lib_table, find_global_lib_table)`
- **Key operations**: detect import library → resolve symbols to shared libraries → rewrite `lib_id`, `Footprint`, and `lib_symbols` cache → optionally refine base symbols to technology variants by matching reference designators against the original EAGLE `.sch`

## Core Logic Flow

### Library Migration (`eagle_kicad_library.py`)
1. Parse EAGLE `.lbr` (XML) → extract `deviceset` > `device` > `technology` tree
2. Open corresponding `.kicad_sym` (KiCad S-expression format)
3. For each device: resolve base symbol name (handles naming variations), create derived variant symbols with `(extends ...)`, add technology attributes as `(property ...)` entries
4. Normalize all `Footprint` properties to use registered fp-lib-table nickname
5. Supports `--symbol-map` JSON for custom EAGLE→KiCad name mappings
6. Supports `--dry-run`, `--verbose`/`--errors-only`, `--overwrite`

### Project Remapping (`eagle_kicad_project.py`)
1. Load `sym-lib-table` and `fp-lib-table` to know registered libraries
2. Index all migrated `.kicad_sym` files → build `symbol→[library stems]` map
3. Detect the project-local import library nickname (auto or `--import-lib`)
4. For each `.kicad_sch` file:
   - Rewrite `(lib_id ...)` from import library → shared library
   - Rewrite `(property "Footprint" ...)` using resolved footprint from symbol
   - Rewrite `(lib_symbols ...)` cache entries
   - Optional variant refinement: when `(property "Reference" ...)` is encountered, look up refdes in EAGLE `.sch` to get technology, then `base → base_TECH` variant repoint
5. Backup original `.kicad_sch` to timestamped `project_backup_<ts>/` before writing

## Conventions & Assumptions

- **Co-location**: both scripts must be in the same directory (project imports from library)
- **Naming**: KiCad's EAGLE importer produces `<deviceset><device>` symbol names; both scripts handle `_` separator variations
- **Footprint lib**: symbol's footprint lives in a `.pretty/` library of the same base name
- **Power symbols**: identified by `#PWR...` refdes; `GND → power:GND` override in project script
- **Reference designators**: assumed preserved by KiCad's EAGLE import
- **Encoding**: tries `utf-8`, `utf-8-sig`, `latin-1`, `cp1252`, `iso-8859-1`

## Important Notes for Development

- The `.kicad_sym` file format is S-expression based — parser is line-oriented, parenthesis-depth-aware (tracks `in_string` and `escaped` state)
- `KiCADSymbolUpdater` caches top-level symbol names (`_top_level_names`) and keeps them in sync as variants are created
- `_escape_symbol_name` converts `"` → `{dblquote}` per KiCad convention
- `_sanitize_name` converts technology names to valid symbol suffixes (strip special chars, collapse underscores)
- `SYMBOL_OVERRIDES` dict in project script is extension point for custom power symbol remapping
- No external dependencies — standard library only (Python 3.8+)
- Tested with KiCad 10

## Common Pitfalls

1. `GND` pin offset issue after "Update Symbols from Library" — KiCad's `power:GND` origin differs from EAGLE's imported GND (see README Limitations)
2. Ambiguous symbol names (same top-level name in multiple libraries) trigger a warning and leave the instance unchanged
3. Script modifies `.kicad_sym` in place — re-runs are safe (skips existing properties), but backups are recommended
