#!/usr/bin/env python3
"""
Migrate custom attributes and technology variants from EAGLE libraries to KiCAD libraries.
Reads attributes from EAGLE .lbr files and applies them to corresponding KiCAD .kicad_sym files.

Also normalizes the footprint-library nickname in every symbol's Footprint
field to match the fp-lib-table, so registering a library under a different
nickname (e.g. to avoid a collision) doesn't leave the symbols pointing at a
stale footprint library.
"""

import xml.etree.ElementTree as ET
import os
import re
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


_LIB_TABLE_RE = re.compile(
    r'\(lib\s+\(name "([^"]+)"\)\s*\(type "([^"]*)"\)\s*\(uri "([^"]+)"\)')


def parse_lib_table(path: str) -> Dict[str, str]:
    """Return {library-file-stem: nickname} for KiCad-type entries in a
    sym-lib-table or fp-lib-table."""
    table = {}
    text = Path(path).read_text(encoding='utf-8')
    for name, lib_type, uri in _LIB_TABLE_RE.findall(text):
        if lib_type.lower() != 'kicad':
            continue
        table[Path(uri.rstrip('/\\')).stem] = name
    return table


def find_global_lib_table(name: str) -> Optional[str]:
    """Locate a KiCAD global library table (e.g. 'sym-lib-table' or
    'fp-lib-table') for this OS, returning the newest version found."""
    if sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA', '')) / 'kicad'
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Preferences' / 'kicad'
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME') or
                    (Path.home() / '.config')) / 'kicad'

    if not base.is_dir():
        return None

    found = []
    for entry in base.iterdir():
        table = entry / name
        if entry.is_dir() and table.is_file():
            try:
                version = tuple(int(p) for p in entry.name.split('.'))
            except ValueError:
                version = (0,)
            found.append((version, str(table)))
    if not found:
        return None
    found.sort()
    return found[-1][1]


def footprint_names_in(pretty_dir) -> Optional[set]:
    """Return the set of footprint names in a .pretty directory, or None if the
    directory does not exist."""
    directory = Path(pretty_dir)
    if not directory.is_dir():
        return None
    return {mod.stem for mod in directory.glob('*.kicad_mod')}


@dataclass
class EagleTechnology:
    """Represents an EAGLE technology variant"""
    name: str
    attributes: Dict[str, str]


@dataclass
class EagleDevice:
    """Represents an EAGLE device and its technology variants"""
    name: str
    package: str
    deviceset: str
    device_name: str  # The actual device element name (e.g., "_D8")
    technologies: List[EagleTechnology]


class EagleLibraryParser:
    """Parse EAGLE .lbr files and extract device information"""
    
    def __init__(self, lbr_path: str):
        self.lbr_path = Path(lbr_path)
        self.devices: Dict[str, EagleDevice] = {}
    
    def parse(self) -> None:
        """Parse the EAGLE library file"""
        try:
            # Try multiple encodings to handle various file formats
            encodings = ['utf-8', 'utf-8-sig', 'latin-1', 'cp1252', 'iso-8859-1']
            tree = None
            
            for encoding in encodings:
                try:
                    tree = ET.parse(self.lbr_path)
                    root = tree.getroot()
                    break
                except (UnicodeDecodeError, ET.ParseError):
                    continue
            
            if tree is None:
                # If XML parsing fails with all encodings, try reading as text and parsing
                for encoding in encodings:
                    try:
                        with open(self.lbr_path, 'r', encoding=encoding) as f:
                            content = f.read()
                        root = ET.fromstring(content)
                        break
                    except (UnicodeDecodeError, ET.ParseError):
                        continue
            
            if tree is None or root is None:
                raise ET.ParseError(f"Could not parse {self.lbr_path} with any supported encoding")
            
            root = tree.getroot() if tree else root
            
            # EAGLE stores component attributes only inside <technology>
            # elements, so each device is processed directly.
            for deviceset in root.findall('.//deviceset'):
                ds_name = deviceset.get('name')
                for device in deviceset.findall('.//device'):
                    self._process_device(device, ds_name)
        except ET.ParseError as e:
            print(f"Error parsing {self.lbr_path}: {e}", file=sys.stderr)
            raise
    
    def _process_device(self, device_elem, deviceset_name: str) -> None:
        """Process a single device element"""
        device_name = device_elem.get('name')
        package = device_elem.get('package', '')
        
        # Store by device name (what gets imported to KiCAD)
        full_name = f"{deviceset_name}/{device_name}" if device_name else deviceset_name
        
        # Extract technologies
        technologies = []
        for tech_elem in device_elem.findall('.//technology'):
            tech_name = tech_elem.get('name', '')
            tech_attrs = {}
            for attr_elem in tech_elem.findall('./attribute'):
                attr_name = attr_elem.get('name', '')
                attr_value = attr_elem.get('value', '')
                if attr_name:
                    tech_attrs[attr_name] = attr_value
            if tech_name or tech_attrs:
                technologies.append(EagleTechnology(name=tech_name, attributes=tech_attrs))
        
        self.devices[full_name] = EagleDevice(
            name=full_name,
            package=package,
            deviceset=deviceset_name,
            device_name=device_name,
            technologies=technologies
        )
    
    def get_device(self, name: str) -> Optional[EagleDevice]:
        """Retrieve a device by name"""
        return self.devices.get(name)
    
    def list_devices(self) -> List[str]:
        """List all available devices"""
        return sorted(self.devices.keys())


class KiCADSymbolUpdater:
    """Update KiCAD symbol files with attributes from EAGLE"""
    
    def __init__(self, kicad_sym_path: str):
        self.sym_path = Path(kicad_sym_path)
        
        # Try multiple encodings to read the file
        encodings = ['utf-8', 'utf-8-sig', 'latin-1', 'cp1252', 'iso-8859-1']
        content = None
        
        for encoding in encodings:
            try:
                content = self.sym_path.read_text(encoding=encoding)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        
        if content is None:
            raise UnicodeDecodeError('unknown', b'', 0, 1, 
                f"Could not read {kicad_sym_path} with any supported encoding")
        
        self.lines = content.splitlines(keepends=True)
        self.changes_made = 0
        self.created_symbols = set()
        self._top_level_names = None

    def symbol_exists(self, symbol_name: str) -> bool:
        """Check if a symbol already exists"""
        symbol_pattern = rf'^\s*\(symbol\s+"{re.escape(symbol_name)}"'

        for line in self.lines:
            if re.search(symbol_pattern, line):
                return True
        return False

    def get_top_level_symbol_names(self) -> set:
        """
        Return the set of top-level symbol names defined in the file.
        Excludes the nested per-unit sub-symbols (e.g. "FOO_1_0"). The result
        is computed once and then kept in sync as variants are created, so it
        stays cheap to query per device.
        """
        if self._top_level_names is None:
            self._top_level_names = self._scan_top_level_symbols()
        return self._top_level_names

    def _scan_top_level_symbols(self) -> set:
        """Scan the file for top-level (symbol "...") definitions, tracking
        parenthesis depth so string literals and nested unit symbols don't
        produce false matches."""
        content = ''.join(self.lines)
        names = set()
        depth = 0
        in_string = False
        escaped = False
        sym_re = re.compile(r'\(\s*symbol\s+"((?:[^"\\]|\\.)*)"')

        for i, ch in enumerate(content):
            if in_string:
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue

            if ch == '"':
                in_string = True
            elif ch == '(':
                depth += 1
                # depth 1 == (kicad_symbol_lib, depth 2 == a top-level symbol
                if depth == 2:
                    match = sym_re.match(content, i)
                    if match:
                        names.add(match.group(1))
            elif ch == ')':
                depth -= 1

        return names
    
    @staticmethod
    def _count_paren_depth(text: str, depth: int, in_string: bool,
                           escaped: bool) -> Tuple[int, bool, bool]:
        """Advance parenthesis depth across `text`, ignoring parens inside
        string literals. Returns the updated (depth, in_string, escaped) so a
        scan can continue across lines."""
        for ch in text:
            if in_string:
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == '"':
                    in_string = False
            elif ch == '"':
                in_string = True
            elif ch == '(':
                depth += 1
            elif ch == ')':
                depth -= 1
        return depth, in_string, escaped

    def get_symbol_definition(self, symbol_name: str) -> Optional[Tuple[int, int]]:
        """
        Find a symbol definition and return (start_line, end_line) indices.
        Returns None if symbol not found.
        """
        symbol_pattern = rf'^\s*\(symbol\s+"{re.escape(symbol_name)}"'
        start_idx = None
        
        for i, line in enumerate(self.lines):
            if re.search(symbol_pattern, line):
                start_idx = i
                break
        
        if start_idx is None:
            return None
        
        # Find the matching closing paren, ignoring parens that appear inside
        # string literals (e.g. parentheses in a property value or description).
        depth = 0
        in_string = False
        escaped = False
        for i in range(start_idx, len(self.lines)):
            depth, in_string, escaped = self._count_paren_depth(
                self.lines[i], depth, in_string, escaped)
            if not in_string and depth == 0:
                return (start_idx, i)

        return None
    
    def _find_extends_line(self, start_idx: int, end_idx: int) -> Optional[int]:
        """
        Return the line index of a symbol's (extends "...") declaration within
        [start_idx, end_idx], or None if the symbol is not derived. The whole
        symbol is scanned: (extends ...) is only ever a direct child of a
        derived symbol, so a full scan cannot false-match nested content, and
        it does not rely on (extends ...) staying near the top of the symbol.
        """
        extends_pattern = r'^\s*\(extends\s+"'
        for i in range(start_idx, end_idx + 1):
            if re.search(extends_pattern, self.lines[i]):
                return i
        return None

    def get_base_symbol(self, symbol_name: str) -> Optional[str]:
        """
        Check if a symbol extends another symbol and return the base symbol name.
        Returns None if symbol doesn't extend anything.
        """
        bounds = self.get_symbol_definition(symbol_name)
        if bounds is None:
            return None

        start_idx, end_idx = bounds
        extends_idx = self._find_extends_line(start_idx, end_idx)
        if extends_idx is None:
            return None

        match = re.search(r'^\s*\(extends\s+"([^"]+)"', self.lines[extends_idx])
        return match.group(1) if match else None
    
    def get_all_properties(self, symbol_name: str) -> Dict[str, str]:
        """
        Get all properties for a symbol, including inherited ones from base symbols.
        Returns dict of {property_name: property_value}
        """
        properties = {}
        
        # Get base symbol properties first (recursively)
        base_symbol = self.get_base_symbol(symbol_name)
        if base_symbol:
            properties.update(self.get_all_properties(base_symbol))
        
        # Then add/override with this symbol's own properties
        bounds = self.get_symbol_definition(symbol_name)
        if bounds is None:
            return properties
        
        start_idx, end_idx = bounds
        prop_pattern = r'^\s*\(property\s+"([^"]+)"\s+"([^"]*)"'
        
        for i in range(start_idx, end_idx + 1):
            match = re.search(prop_pattern, self.lines[i])
            if match:
                prop_name = match.group(1)
                prop_value = match.group(2)
                properties[prop_name] = prop_value
        
        return properties
    
    def create_variant_symbol(self, base_name: str, variant_name: str, copy_standard_props: bool = True) -> bool:
        """
        Create a new variant symbol by extending the base symbol.
        Optionally copies standard properties (Reference, Footprint, Description) from base.
        Returns True if successful.
        """
        if self.symbol_exists(variant_name):
            return False
        
        bounds = self.get_symbol_definition(base_name)
        if bounds is None:
            return False
        
        start_idx, end_idx = bounds
        
        # Create new symbol definition that extends the base
        variant_def = [f'  (symbol "{variant_name}"\n', f'    (extends "{base_name}")\n']
        
        # Copy standard properties from base symbol if requested
        # NOTE: We exclude 'Value' because technology variants typically have different values
        # (e.g., different resistor values, capacitor values, etc.)
        if copy_standard_props:
            standard_props = ['Reference', 'Footprint', 'Datasheet', 'Description', 
                            'ki_keywords', 'ki_description', 'ki_fp_filters']
            base_props = self.get_all_properties(base_name)
            
            for prop_name in standard_props:
                if prop_name in base_props:
                    # Properly escape quotes and backslashes
                    prop_value = base_props[prop_name].replace('\\', '\\\\').replace('"', '\\"')
                    # Add the property to the variant definition
                    variant_def.append(f'    (property "{prop_name}" "{prop_value}"\n')
                    variant_def.append(f'      (at 0 0 0)\n')
                    variant_def.append(f'      (effects (font (size 1.27 1.27)) hide)\n')
                    variant_def.append(f'    )\n')
        
        variant_def.append(f'  )\n')
        
        # Insert after the base symbol
        insert_idx = end_idx + 1
        self.lines[insert_idx:insert_idx] = variant_def
        self.created_symbols.add(variant_name)
        if self._top_level_names is not None:
            self._top_level_names.add(variant_name)

        return True
    
    def add_property(self, symbol_name: str, prop_name: str, prop_value: str) -> bool:
        """
        Add a property to a KiCAD symbol.
        Returns True if successful, False if symbol not found.
        """
        # Properly escape backslashes first, then quotes
        escaped_value = prop_value.replace('\\', '\\\\').replace('"', '\\"')
        
        bounds = self.get_symbol_definition(symbol_name)
        if bounds is None:
            return False
        
        start_idx, end_idx = bounds
        
        # Insert after the (extends ...) line for derived symbols, otherwise
        # right after the symbol header. Keeping properties below (extends ...)
        # matches KiCAD's own ordering and keeps (extends ...) the first child.
        extends_idx = self._find_extends_line(start_idx, end_idx)
        if extends_idx is not None:
            insert_idx = extends_idx + 1
        else:
            insert_idx = start_idx + 1
            for i in range(start_idx + 1, end_idx + 1):
                line = self.lines[i]
                if line.strip() and not line.strip().startswith(';'):
                    insert_idx = i
                    break
        
        # Create the property line(s)
        indent = '    '
        prop_line = f'{indent}(property "{prop_name}" "{escaped_value}"\n'
        prop_line += f'{indent}  (at 0 0 0)\n'
        prop_line += f'{indent}  (effects (font (size 1.27 1.27) (thickness 0.15)) hide)\n'
        prop_line += f'{indent})\n'
        
        # Insert the property
        self.lines.insert(insert_idx, prop_line)
        self.changes_made += 1
        
        return True
    
    def property_exists(self, symbol_name: str, prop_name: str) -> bool:
        """
        Check if a symbol already has a property with this name.
        This checks the symbol's own properties AND inherited properties from base symbols.
        """
        all_props = self.get_all_properties(symbol_name)
        return prop_name in all_props

    def normalize_footprint_library(self, nickname: str,
                                    known_footprints: Optional[set] = None
                                    ) -> Tuple[int, set]:
        """
        Rewrite the library prefix of every "Footprint" property so it uses
        `nickname`. The footprint name (the part after ':') is preserved.

        This conforms the symbols to whatever nickname the footprint library is
        registered under, so the file no longer depends on how the library
        happened to be named when KiCAD migrated it.

        If `known_footprints` is given, a Footprint whose name is not in that
        set is left untouched (it may belong to a different library); those
        names are returned so the caller can report them.

        Returns (rewritten_count, set_of_unrecognized_footprint_names).
        """
        fp_re = re.compile(r'\(property "Footprint" "([^"]*)"')
        rewritten = 0
        unrecognized = set()
        for i, line in enumerate(self.lines):
            match = fp_re.search(line)
            if not match:
                continue
            value = match.group(1)
            if not value:
                continue  # empty Footprint field -- leave it alone
            fp_name = value.split(':', 1)[1] if ':' in value else value
            if known_footprints is not None and fp_name not in known_footprints:
                unrecognized.add(fp_name)
                continue
            new_value = f"{nickname}:{fp_name}"
            if new_value != value:
                self.lines[i] = (line[:match.start(1)] + new_value
                                 + line[match.end(1):])
                rewritten += 1
        return rewritten, unrecognized

    def save(self) -> None:
        """Write changes back to the KiCAD file"""
        # Try to write with UTF-8 first, fall back to other encodings if needed
        encodings = ['utf-8', 'utf-8-sig', 'latin-1', 'cp1252', 'iso-8859-1']
        
        content = ''.join(self.lines)
        for encoding in encodings:
            try:
                self.sym_path.write_text(content, encoding=encoding)
                return
            except (UnicodeEncodeError, LookupError):
                continue
        
        raise UnicodeEncodeError('unknown', '', 0, 1, 
            f"Could not write to {self.sym_path} with any supported encoding")


class MigrationOrchestrator:
    """Orchestrate the migration from EAGLE to KiCAD"""
    
    def __init__(self, eagle_lbr: str, kicad_sym: str, symbol_mapping: Dict[str, str] = None):
        """
        eagle_lbr: Path to EAGLE .lbr library file
        kicad_sym: Path to KiCAD .kicad_sym symbol file
        symbol_mapping: Optional dict mapping EAGLE device names to KiCAD symbol names
                       (e.g., {"R0603/THICK_FILM": "R_0603_THICK_FILM"})
        """
        self.eagle_parser = EagleLibraryParser(eagle_lbr)
        self.kicad_updater = KiCADSymbolUpdater(kicad_sym)
        self.symbol_mapping = symbol_mapping or {}
        self.migration_log = []
    
    def migrate(self, verbose: bool = False, errors_only: bool = False, skip_existing: bool = True) -> Tuple[int, int, int]:
        """
        Migrate attributes from EAGLE to KiCAD, handling each technology variant separately.
        Returns (attributes_added, attributes_skipped, symbols_not_found)
        """
        self.eagle_parser.parse()
        
        attrs_added = 0
        attrs_skipped = 0
        symbols_not_found = 0
        
        for eagle_name in self.eagle_parser.list_devices():
            device = self.eagle_parser.get_device(eagle_name)
            
            # Match the base symbol against the names KiCAD actually imported,
            # rather than assuming one fixed deviceset+device spelling.
            base_kicad_name = self._resolve_base_symbol(device, eagle_name)
            
            should_print = verbose and not errors_only
            
            if should_print:
                print(f"\nProcessing {eagle_name}")
            
            # Handle each technology variant separately
            if device.technologies:
                for tech in device.technologies:
                    # For single unnamed technology with attributes, still process it
                    # but don't create a separate variant symbol
                    if not tech.name or not tech.name.strip():
                        # Unnamed technology - add its attributes to the base symbol
                        if should_print and tech.attributes:
                            print(f"  Unnamed technology variant (adding to base)")
                        
                        for attr_name, attr_value in tech.attributes.items():
                            if skip_existing and self.kicad_updater.property_exists(base_kicad_name, attr_name):
                                if should_print:
                                    print(f"    ⊘ Skipped (exists): {attr_name}")
                                attrs_skipped += 1
                            elif self.kicad_updater.add_property(base_kicad_name, attr_name, attr_value):
                                if should_print:
                                    print(f"    ✓ Added to base: {attr_name} = {attr_value}")
                                attrs_added += 1
                            else:
                                print(f"Processing {eagle_name}")
                                print(f"    ✗ Failed to add attribute to base: {attr_name}")
                                symbols_not_found += 1
                        continue
                    
                    variant_kicad_name, variant_exists = self._resolve_variant_symbol(
                        base_kicad_name, tech.name)

                    if should_print:
                        print(f"  Technology variant: {tech.name} -> {variant_kicad_name}")

                    # If KiCAD already imported a symbol for this technology,
                    # attributes are added straight to it. Otherwise create a
                    # derived variant from the base symbol.
                    if not variant_exists:
                        if self.kicad_updater.create_variant_symbol(base_kicad_name, variant_kicad_name):
                            if should_print:
                                print(f"    ✓ Created variant symbol")
                        else:
                            print(f"Processing {eagle_name}")
                            print(f"  Technology variant: {tech.name} -> {variant_kicad_name}")
                            print(f"    ✗ Could not create variant symbol "
                                  f"(base symbol \"{base_kicad_name}\" not found)")
                            symbols_not_found += 1
                            continue
                    
                    # Add technology-specific attributes to variant symbol
                    for attr_name, attr_value in tech.attributes.items():
                        # Get all inherited properties to check if we need to override
                        inherited_props = self.kicad_updater.get_all_properties(variant_kicad_name)
                        inherited_value = inherited_props.get(attr_name)
                        
                        # Check if this property exists directly on the variant (not inherited)
                        variant_bounds = self.kicad_updater.get_symbol_definition(variant_kicad_name)
                        if variant_bounds:
                            start_idx, end_idx = variant_bounds
                            prop_pattern = rf'^\s*\(property\s+"{re.escape(attr_name)}"'
                            prop_exists_on_variant = any(re.search(prop_pattern, self.kicad_updater.lines[i]) 
                                                        for i in range(start_idx, end_idx + 1))
                        else:
                            prop_exists_on_variant = False
                        
                        # Skip if property already exists on the variant itself
                        if skip_existing and prop_exists_on_variant:
                            if should_print:
                                print(f"    ⊘ Skipped (exists on variant): {attr_name}")
                            attrs_skipped += 1
                        # Skip if inherited value matches what we want to add
                        elif skip_existing and inherited_value == attr_value:
                            if should_print:
                                print(f"    ⊘ Skipped (inherited, same value): {attr_name} = {attr_value}")
                            attrs_skipped += 1
                        # Add/override if value differs from inherited or doesn't exist
                        elif self.kicad_updater.add_property(variant_kicad_name, attr_name, attr_value):
                            if inherited_value and inherited_value != attr_value:
                                if should_print:
                                    print(f"    ✓ Added (overrides base): {attr_name} = {attr_value} (was: {inherited_value})")
                            else:
                                if should_print:
                                    print(f"    ✓ Added: {attr_name} = {attr_value}")
                            attrs_added += 1
                        else:
                            print(f"Processing {eagle_name}")
                            print(f"  Technology variant: {tech.name} -> {variant_kicad_name}")
                            print(f"    ✗ Failed to add attribute: {attr_name}")
                            symbols_not_found += 1
            
            self.migration_log.append({
                'eagle_name': eagle_name,
                'kicad_name': base_kicad_name,
                'technologies_count': len(device.technologies)
            })
        
        return attrs_added, attrs_skipped, symbols_not_found
    
    def _resolve_base_symbol(self, device: EagleDevice, eagle_name: str) -> str:
        """
        Determine the KiCAD base-symbol name for an EAGLE device.

        Rather than assuming a single deviceset+device spelling, this checks
        candidate names against the symbols KiCAD's importer actually
        produced. Falls back to the primary guess when nothing matches, so the
        existing "symbol not found" reporting still shows a sensible name.
        """
        if eagle_name in self.symbol_mapping:
            return self.symbol_mapping[eagle_name]

        deviceset = self._escape_symbol_name(device.deviceset)
        dev = self._escape_symbol_name(device.device_name or '')
        primary = f"{deviceset}{dev}"

        candidates = [primary]
        if dev and not dev.startswith('_'):
            # Some imports separate deviceset and device with an underscore.
            candidates.append(f"{deviceset}_{dev}")

        existing = self.kicad_updater.get_top_level_symbol_names()
        for cand in candidates:
            if cand in existing:
                return cand
        return primary

    def _resolve_variant_symbol(self, base_name: str, tech_name: str) -> Tuple[str, bool]:
        """
        Determine the KiCAD symbol name for a named technology variant.

        KiCAD's EAGLE importer sometimes folds the technology name directly
        onto the symbol name (e.g. deviceset "MAX97220" + technology "A" ->
        "MAX97220A"). Such already-imported symbols are matched first so we
        attach attributes to them instead of failing to create a duplicate.
        When nothing matches, the script's own derived-variant name
        (base + "_" + sanitized technology) is returned for creation.

        Returns (name, exists).
        """
        existing = self.kicad_updater.get_top_level_symbol_names()
        raw = self._escape_symbol_name(tech_name)
        sanitized = self._sanitize_name(tech_name)

        # Technology folded straight onto the base name, with no separator.
        for folded in (f"{base_name}{raw}", f"{base_name}{sanitized}"):
            if folded in existing:
                return folded, True

        # The script's own derived-variant naming convention.
        variant = f"{base_name}_{sanitized}"
        return variant, variant in existing

    def _escape_symbol_name(self, name: str) -> str:
        """Escape special characters in symbol names using KiCAD's format"""
        # KiCAD escapes quotes as {dblquote}
        name = name.replace('"', '{dblquote}')
        return name
    
    def _sanitize_name(self, name: str) -> str:
        """Convert EAGLE technology name to valid symbol name suffix"""
        # First escape KiCAD special characters
        sanitized = self._escape_symbol_name(name)
        # Remove other special characters, replace spaces with underscores
        sanitized = re.sub(r'[^a-zA-Z0-9_\{\}]', '_', sanitized)
        # Remove leading/trailing underscores
        sanitized = sanitized.strip('_')
        # Collapse multiple underscores
        sanitized = re.sub(r'_+', '_', sanitized)
        return sanitized or 'VARIANT'

    
    def save_kicad(self) -> None:
        """Save the updated KiCAD file"""
        self.kicad_updater.save()
    
    def print_summary(self) -> None:
        """Print migration summary"""
        print("\n=== Migration Summary ===")
        print(f"Total devices processed: {len(self.migration_log)}")
        
        devices_with_techs = sum(1 for e in self.migration_log if e['technologies_count'] > 0)
        print(f"Devices with technologies: {devices_with_techs}")

        if devices_with_techs > 0:
            print("\nDetails:")
            for entry in self.migration_log:
                if entry['technologies_count'] > 0:
                    print(f"  {entry['eagle_name']}")
                    print(f"    -> {entry['kicad_name']}: {entry['technologies_count']} techs")


def main():
    """Example usage"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Migrate custom attributes from EAGLE libraries to KiCAD'
    )
    parser.add_argument('eagle_lbr', nargs='?', help='Path to EAGLE .lbr library file')
    parser.add_argument('kicad_sym', nargs='?', help='Path to KiCAD .kicad_sym symbol file')
    parser.add_argument('--batch', '-b', action='store_true', 
                       help='Batch mode: process all .lbr and .kicad_sym pairs in current directory')
    parser.add_argument('--symbol-map', help='JSON file mapping EAGLE device names to KiCAD symbol names')
    parser.add_argument('--fp-lib-table',
                       help='KiCAD fp-lib-table used to normalize footprint-library '
                            'nicknames inside the symbols (default: the global table)')
    parser.add_argument('--verbose', '-v', action='store_true', help='Verbose output')
    parser.add_argument('--errors-only', '-e', action='store_true', help='Only show errors (implies verbose for errors)')
    parser.add_argument('--dry-run', action='store_true', help='Don\'t save changes')
    parser.add_argument('--overwrite', action='store_true', help='Overwrite existing properties')
    
    args = parser.parse_args()
    
    symbol_map = {}
    if args.symbol_map:
        import json
        with open(args.symbol_map) as f:
            symbol_map = json.load(f)

    fp_table = _load_fp_lib_table(args.fp_lib_table)

    try:
        if args.batch:
            run_batch_migration(symbol_map, args.verbose, args.errors_only,
                                args.dry_run, args.overwrite, fp_table)
        else:
            if not args.eagle_lbr or not args.kicad_sym:
                parser.print_help()
                sys.exit(1)

            run_single_migration(args.eagle_lbr, args.kicad_sym, symbol_map,
                                 args.verbose, args.errors_only, args.dry_run,
                                 args.overwrite, fp_table)

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def _load_fp_lib_table(explicit_path: Optional[str]) -> Optional[Dict[str, str]]:
    """Resolve and parse the fp-lib-table; return {stem: nickname}, or None if
    no table is available (footprint normalization is then skipped)."""
    path = explicit_path or find_global_lib_table('fp-lib-table')
    if not path:
        print("Note: no global fp-lib-table found - footprint-library nicknames "
              "will not be normalized (pass --fp-lib-table to enable).",
              file=sys.stderr)
        return None
    if not Path(path).is_file():
        print(f"Note: fp-lib-table not found at {path} - footprint nicknames "
              f"will not be normalized.", file=sys.stderr)
        return None
    try:
        table = parse_lib_table(path)
    except OSError as exc:
        print(f"Note: could not read fp-lib-table {path}: {exc}", file=sys.stderr)
        return None
    print(f"Footprint library table: {path}  ({len(table)} libraries)")
    return table


def _normalize_footprints(updater, sym_path: Path,
                          fp_table: Optional[Dict[str, str]]) -> int:
    """Normalize footprint-library nicknames in one symbol library and print a
    short summary. Returns the number of references rewritten."""
    if fp_table is None:
        return 0
    stem = sym_path.stem
    nickname = fp_table.get(stem)
    if not nickname:
        print(f"  Footprint nicknames: '{stem}' is not in the fp-lib-table - skipped")
        return 0
    known = footprint_names_in(sym_path.with_name(stem + '.pretty'))
    rewritten, unrecognized = updater.normalize_footprint_library(nickname, known)
    suffix = "" if known is not None else "  (no .pretty found; names unverified)"
    print(f"  Footprint refs set to '{nickname}': {rewritten}{suffix}")
    if unrecognized:
        print(f"  WARNING: footprints not in {stem}.pretty (left as-is): "
              f"{', '.join(sorted(unrecognized))}")
    return rewritten


def run_single_migration(eagle_lbr, kicad_sym, symbol_map, verbose, errors_only,
                         dry_run, overwrite, fp_table=None):
    """Run migration for a single library pair"""
    orchestrator = MigrationOrchestrator(eagle_lbr, kicad_sym, symbol_map)
    attrs_added, attrs_skipped, not_found = orchestrator.migrate(
        verbose=verbose or errors_only,
        errors_only=errors_only,
        skip_existing=not overwrite
    )

    print(f"\nResults:")
    print(f"  Attributes added: {attrs_added}")
    print(f"  Attributes skipped (already exist): {attrs_skipped}")
    print(f"  Symbols not found: {not_found}")

    _normalize_footprints(orchestrator.kicad_updater, Path(kicad_sym), fp_table)

    orchestrator.print_summary()
    
    if not dry_run:
        orchestrator.save_kicad()
        print(f"\nUpdated KiCAD file saved to {kicad_sym}")
    else:
        print("\n(Dry-run mode: no changes saved)")


def run_batch_migration(symbol_map, verbose, errors_only, dry_run, overwrite,
                        fp_table=None):
    """Run migration for all .lbr and .kicad_sym pairs in current directory"""
    cwd = Path('.')

    # Find all .lbr files
    lbr_files = sorted(cwd.glob('*.lbr'))
    if not lbr_files:
        print("No .lbr files found in current directory")
        return

    print(f"Found {len(lbr_files)} EAGLE library file(s)\n")

    total_attrs_added = 0
    total_attrs_skipped = 0
    total_symbols_not_found = 0
    total_fp_normalized = 0
    processed = 0
    failed = 0
    
    for lbr_file in lbr_files:
        # Look for corresponding .kicad_sym file with same base name
        sym_file = cwd / (lbr_file.stem + '.kicad_sym')
        
        if not sym_file.exists():
            print(f"⊘ Skipped {lbr_file.name}: no corresponding {sym_file.name}")
            continue
        
        print(f"\n{'='*60}")
        print(f"Processing: {lbr_file.name} -> {sym_file.name}")
        print(f"{'='*60}")
        
        try:
            orchestrator = MigrationOrchestrator(str(lbr_file), str(sym_file), symbol_map)
            attrs_added, attrs_skipped, not_found = orchestrator.migrate(
                verbose=verbose or errors_only,
                errors_only=errors_only,
                skip_existing=not overwrite
            )
            
            print(f"\nResults for {lbr_file.name}:")
            print(f"  Attributes added: {attrs_added}")
            print(f"  Attributes skipped: {attrs_skipped}")
            print(f"  Symbols not found: {not_found}")

            total_fp_normalized += _normalize_footprints(
                orchestrator.kicad_updater, sym_file, fp_table)

            total_attrs_added += attrs_added
            total_attrs_skipped += attrs_skipped
            total_symbols_not_found += not_found
            
            if not dry_run:
                orchestrator.save_kicad()
                print(f"  ✓ Saved to {sym_file.name}")
            else:
                print(f"  (Dry-run: no changes saved)")
            
            processed += 1
        
        except Exception as e:
            print(f"  ✗ Error processing {lbr_file.name}: {e}")
            failed += 1
    
    print(f"\n{'='*60}")
    print(f"Batch Migration Complete")
    print(f"{'='*60}")
    print(f"Processed: {processed} / {len(lbr_files)}")
    print(f"Failed: {failed}")
    print(f"\nTotal Results:")
    print(f"  Attributes added: {total_attrs_added}")
    print(f"  Attributes skipped: {total_attrs_skipped}")
    print(f"  Symbols not found: {total_symbols_not_found}")
    print(f"  Footprint refs normalized: {total_fp_normalized}")
    
    if dry_run:
        print(f"\n(Dry-run mode: no changes saved)")


if __name__ == '__main__':
    main()
