# Knowledge Base — EAGLE-to-KiCad Migration

## File Formats

### EAGLE `.lbr` (XML)
```xml
<library>
  <deviceset name="RESISTOR">
    <devices>
      <device name="0402" package="0402">
        <technologies>
          <technology name="THICK_FILM">
            <attribute name="MPN" value="RC0402FR-0710KL"/>
            <attribute name="Tolerance" value="±1%"/>
          </technology>
        </technologies>
      </device>
    </devices>
  </deviceset>
</library>
```
- Each `<device>` can contain multiple `<technology>` elements (named variants)
- Technology attributes carry BOM-relevant values
- Device `name` values like `""`, `"_D8"` — may be empty or have special prefixes

### KiCad `.kicad_sym` (S-expressions)
```
(kicad_symbol_lib (version 20240126) (generator eagle)
  (symbol "RESISTOR0402" (pin_numbers ...) (pin_names ...)
    (extends "BASE_SYM")
    (property "Reference" "R" (at 0 0 0) (effects (font ...)))
    (property "Footprint" "Resistors:0402" ...)
    (property "MPN" "RC0402FR-0710KL" (at 0 0 0) (effects ...))
    (symbol "RESISTOR0402_1_1" ...)
  )
)
```
- Top-level `(symbol ...)` contains `(extends ...)` for derived variants
- `(property ...)` holds all metadata (Reference, Value, Footprint, custom attributes)
- Nested `(symbol ...)` blocks are per-unit sub-symbols
- Parenthesis-depth tracking is essential for correct parsing

### KiCad `.kicad_sch` (S-expressions)
```
(kicad_sch (version 20240126)
  (symbol (lib_id "ImportLib:RESISTOR0402")
    (property "Reference" "R1" (at ...) ...)
    (property "Footprint" "Resistors:R_0402" ...)
    (instances ...)
  )
  (lib_symbols
    (symbol "ImportLib:RESISTOR0402" ...)
  )
)
```
- Each placed instance has `(lib_id ...)` — key target for remapping
- `(lib_symbols ...)` block caches full symbol definitions in the schematic
- Power symbols use `#PWR...` reference scheme

### KiCad Library Tables
- `sym-lib-table` and `fp-lib-table` — global KiCad config files
- Location depends on OS:
  - Windows: `%APPDATA%/kicad/<version>/`
  - macOS: `~/Library/Preferences/kicad/<version>/`
  - Linux: `$XDG_CONFIG_HOME/kicad/<version>/` (or `~/.config/kicad/`)
- Format: `(lib (name "Nickname") (type "KiCad") (uri "..."))`
- Script picks the newest version directory when multiple exist

## Symbol Name Resolution

### Base symbol name candidates (library script)
For an EAGLE device `deviceset="RESISTOR"`, `device="0402"`:
Primary: `RESISTOR0402`
Fallback: `RESISTOR_0402`

### Variant symbol name candidates (library & project scripts)
Technology `name="THICK_FILM"`:
Folded (no separator): `RESISTOR0402THICK_FILM` or `RESISTOR0402Thick_Film`
Derived (underscore): `RESISTOR0402_THICK_FILM`

### Technology name sanitization (`_sanitize_name`)
1. Escape `"` → `{dblquote}`
2. Replace non-alphanumeric/`{}` chars with `_`
3. Strip leading/trailing `_`
4. Collapse multiple `_` → single `_`
5. Fallback to `VARIANT` if empty

## Footprint Normalization

- Library script rewrites `Footprint` properties from file-stem-prefixed to nickname-prefixed
- Checks against `.pretty/` directory contents to verify footprints exist
- Only rewrites footprints whose name is in the `.pretty/` folder (or all if no `.pretty/` found)
- Unrecognized footprints are left untouched and reported as warnings

## Variant Refinement (project script)

1. After remapping `(lib_id ...)` to base symbol in shared library, script waits for the `(property "Reference" ...)` line of the same instance
2. Looks up the refdes in the parsed EAGLE `.sch` → gets `technology` attribute
3. Verifies the EAGLE deviceset+device matches the KiCad base name
4. Repoints `lib_id` from `Library:BASE` to `Library:BASE_TECH`
5. Falls back gracefully: no EAGLE part → power/mounting-hole, no technology → single-variant part, base mismatch, variant missing

## Overrides & Extension Points

### `SYMBOL_OVERRIDES` (in `eagle_kicad_project.py:44-46`)
- Dict mapping symbol name → explicit `lib_id`
- Default: `{"GND": "power:GND"}`
- Add entries for power symbols not in migrated libraries

### `--symbol-map` (library script)
- JSON file: `{"EAGLE_device_name": "KiCad_symbol_name"}`
- Overrides automatic name resolution

## File Encoding Strategy

Both scripts try encodings in this order:
1. `utf-8`
2. `utf-8-sig` (BOM)
3. `latin-1`
4. `cp1252`
5. `iso-8859-1`

Write also tries same order if UTF-8 fails.

## Key Design Decisions

- **Line-oriented parsing** (not full S-expression tree) for performance and simplicity
- **Parenthesis-depth scanning** with string-literal awareness for correctness
- **Shallow symbol index** (`get_top_level_symbol_names`) computed once, kept in sync
- **Properties inserted after `(extends ...)`** for derived symbols to match KiCad's own ordering
- **Standard properties copied to variant** (Reference, Footprint, Datasheet, Description, ki_*) but NOT Value (which differs per technology)
- **`skip_existing` behavior** (default) prevents overwriting manually-set properties; `--overwrite` flag overrides
- **Backup before write** in project script: timestamped subdirectory preserves originals
