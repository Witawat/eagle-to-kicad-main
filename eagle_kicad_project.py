#!/usr/bin/env python3
"""
Convert an imported EAGLE/KiCAD project to use the shared migrated libraries.

KiCAD's EAGLE project importer puts every placed symbol in a single
project-local import library, and discards each part's EAGLE "technology"
selection (the choice that carries the MPN). This script does two steps of
the cleanup in one pass over the .kicad_sch files:

  REMAP  - rewrite each placed symbol's (lib_id ...) to the matching shared
           library, set its (property "Footprint" ...) from the symbol
           library's own Footprint field (resolved via the fp-lib-table), and
           update the embedded (lib_symbols ...) cache keys.

  VARIANT REFINEMENT  (on by default; pass --no-variants to skip)
         - re-point each instance from its base symbol to the specific
           technology variant -- e.g.
              Passives:CAPACITOR_NP_0402 -> Passives:CAPACITOR_NP_0402_100NF
           by looking up the part's `technology` attribute in the original
           EAGLE .sch, matched by reference designator.

After running, open the project in KiCAD and run
"Tools -> Update Symbols from Library" to rebuild the lib_symbols cache and
pull each variant's MPN and custom fields into the design.
"""

import argparse
import collections
import glob
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional, Tuple

from eagle_kicad_library import (KiCADSymbolUpdater, parse_lib_table,
                                  find_global_lib_table)


# Symbols not present in the migrated libraries -> explicit target lib_id.
SYMBOL_OVERRIDES = {
    "GND": "power:GND",
}

_LIBID_RE = re.compile(r'^(\s*\(lib_id ")([^"]*)(".*)$')
_FP_RE = re.compile(r'^(\s*\(property "Footprint" ")([^"]*)(".*)$')
_CACHE_RE = re.compile(r'^(\s*\(symbol ")([^"]*)(".*)$')
_REF_RE = re.compile(r'^\s*\(property "Reference" "([^"]*)"')


def _escape_symbol_name(name: str) -> str:
    return (name or '').replace('"', '{dblquote}')


def _sanitize_technology(tech: str) -> str:
    """Match MigrationOrchestrator._sanitize_name in eagle_kicad_library."""
    s = _escape_symbol_name(tech)
    s = re.sub(r'[^a-zA-Z0-9_{}]', '_', s)
    s = s.strip('_')
    s = re.sub(r'_+', '_', s)
    return s or 'VARIANT'


def parse_eagle_schematic(path: str) -> Dict[str, Dict[str, str]]:
    """Return {refdes: {'technology','deviceset','device'}} for every part."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise SystemExit(f"ERROR: could not parse EAGLE schematic {path}: {exc}")
    parts = {}
    for part in root.iter('part'):
        name = part.get('name')
        if name:
            parts[name] = {
                'technology': part.get('technology'),
                'deviceset': part.get('deviceset', ''),
                'device': part.get('device', ''),
            }
    return parts


class Resolver:
    """Resolve an imported symbol to the shared migrated libraries, and -- if
    given an EAGLE technology -- refine a base resolution to a specific
    variant symbol."""

    def __init__(self, sym_table, fp_table, library_dir):
        self.sym_table = sym_table
        self.fp_table = fp_table
        self.updaters = {}            # lib stem -> KiCADSymbolUpdater
        self.sym_to_stems = {}        # symbol name -> [lib stems]
        self.names_by_stem = {}       # lib stem -> set of top-level names
        self._cache = {}

        # A symbol's Footprint field may prefix the footprint name with either
        # the library's file stem (the "Migrate Libraries" default) or the
        # registered nickname (after the library script's normalization pass).
        # Accept both forms.
        self._fp_prefix_to_nick = dict(fp_table)
        self._fp_prefix_to_nick.update({n: n for n in fp_table.values()})

        for path in sorted(glob.glob(os.path.join(library_dir, '*.kicad_sym'))):
            stem = Path(path).stem
            if stem not in sym_table:
                continue
            updater = KiCADSymbolUpdater(path)
            self.updaters[stem] = updater
            names = updater.get_top_level_symbol_names()
            self.names_by_stem[stem] = names
            for sym in names:
                self.sym_to_stems.setdefault(sym, []).append(stem)

    @property
    def target_nicknames(self):
        return {self.sym_table[stem] for stem in self.updaters}

    def resolve(self, name):
        if name not in self._cache:
            self._cache[name] = self._resolve(name)
        return self._cache[name]

    def _resolve(self, name):
        if name in SYMBOL_OVERRIDES:
            return {'status': 'override', 'lib_id': SYMBOL_OVERRIDES[name],
                    'footprint': None, 'nickname': None, 'stem': None}

        stems = self.sym_to_stems.get(name, [])
        if not stems:
            return {'status': 'unresolved', 'footprint': None}
        if len(stems) > 1:
            return {'status': 'ambiguous', 'libs': sorted(stems),
                    'footprint': None}

        stem = stems[0]
        nickname = self.sym_table[stem]
        result = {'status': 'ok', 'lib_id': f"{nickname}:{name}",
                  'footprint': None, 'nickname': nickname, 'stem': stem}

        # Footprint: take the symbol's own Footprint field (collision-free)
        # and remap the library prefix through the fp-lib-table.
        fp_field = self.updaters[stem].get_all_properties(name).get('Footprint', '')
        if fp_field and ':' in fp_field:
            fp_prefix, fp_name = fp_field.split(':', 1)
            fp_nick = self._fp_prefix_to_nick.get(fp_prefix)
            if fp_nick:
                result['footprint'] = f"{fp_nick}:{fp_name}"
            else:
                result['fp_warning'] = (
                    f"footprint library '{fp_prefix}' is not registered "
                    f"(neither stem nor nickname in fp-lib-table)")
        elif fp_field:
            result['fp_warning'] = (
                f"library Footprint '{fp_field}' has no library prefix")
        return result


class Report:
    def __init__(self):
        self.symbols = {}        # name -> first resolution dict
        self.instances = {}      # name -> instance count
        self.lib_id_rewrites = 0
        self.footprint_rewrites = 0
        self.cache_rewrites = 0
        # Variant refinement counters (only used when variants are on)
        self.repointed = {}      # (base, variant) -> count
        self.no_technology = 0
        self.no_eagle_part = 0
        self.base_mismatch = []  # (refdes, instance_base, eagle_base)
        self.variant_missing = []  # (refdes, wanted lib_id)

    def see_instance(self, name, res):
        self.symbols.setdefault(name, res)
        self.instances[name] = self.instances.get(name, 0) + 1

    @property
    def total_repointed(self):
        return sum(self.repointed.values())


def detect_import_nicknames(sch_files, target_nicks):
    """Symbol-library nicknames used in the schematics that are not targets."""
    nicks = set()
    for path in sch_files:
        for line in Path(path).read_text(encoding='utf-8').splitlines():
            m = _LIBID_RE.match(line)
            if m and ':' in m.group(2):
                nicks.add(m.group(2).split(':', 1)[0])
    return sorted(nicks - target_nicks)


def _refine_to_variant(refdes, base_name, nickname, stem,
                       resolver, eagle_parts, out, libid_idx, report):
    """Try to refine a previously-written base lib_id to a variant. Updates
    out[libid_idx] in place and records the outcome in `report`."""
    part = eagle_parts.get(refdes)
    if part is None:
        report.no_eagle_part += 1            # power symbols, mount holes, ...
        return
    tech = part['technology']
    if not tech:
        report.no_technology += 1            # single-technology part
        return
    eagle_base = (_escape_symbol_name(part['deviceset'])
                  + _escape_symbol_name(part['device']))
    if eagle_base != base_name:
        report.base_mismatch.append((refdes, base_name, eagle_base))
        return
    variant = f"{base_name}_{_sanitize_technology(tech)}"
    if variant not in resolver.names_by_stem.get(stem, set()):
        report.variant_missing.append((refdes, f"{nickname}:{variant}"))
        return
    m = _LIBID_RE.match(out[libid_idx])
    out[libid_idx] = m.group(1) + f"{nickname}:{variant}" + m.group(3)
    report.repointed[(base_name, variant)] = report.repointed.get(
        (base_name, variant), 0) + 1


def process_schematic(text, resolver, import_nick, eagle_parts, report):
    """Rewrite the schematic text.

    Per placed instance, one decision: resolve name -> shared library
    (writing the base lib_id immediately), then refine to a variant when the
    Reference line arrives and the part has a technology in `eagle_parts`.
    Passing eagle_parts=None disables the variant refinement step entirely.
    """
    out = []
    pending = None       # resolution dict, kept until the Footprint line
    libid_idx = None     # index in `out` of the current instance's lib_id
    pending_base = None  # symbol name (for variant lookup)
    pending_nick = None  # new nickname
    pending_stem = None  # library stem
    cache_renames = {}   # old symbol name -> new name (for sub-symbol fixup)

    for line in text.split('\n'):
        # lib_symbols cache entry header
        m = _CACHE_RE.match(line)
        if m and ':' in m.group(2):
            nick, _, name = m.group(2).partition(':')
            if nick == import_nick:
                res = resolver.resolve(name)
                if res['status'] in ('ok', 'override'):
                    new_name = res['lib_id'].split(':', 1)[-1]
                    if new_name != name:
                        cache_renames[name] = new_name
                    line = m.group(1) + res['lib_id'] + m.group(3)
                    report.cache_rewrites += 1
            out.append(line)
            continue

        # Rename nested sub-symbols when an override changed the parent name
        if cache_renames:
            m = _CACHE_RE.match(line)
            if m and ':' not in m.group(2):
                for old_name, new_name in cache_renames.items():
                    sub_m = re.match(
                        rf'^{re.escape(old_name)}(_\d+_\d+)$', m.group(2))
                    if sub_m:
                        line = (m.group(1) + new_name
                                + sub_m.group(1) + m.group(3))
                        report.cache_rewrites += 1
                        break
                out.append(line)
                continue

        # placed-instance (lib_id "...")
        m = _LIBID_RE.match(line)
        if m and ':' in m.group(2):
            nick, _, name = m.group(2).partition(':')
            if nick == import_nick:
                res = resolver.resolve(name)
                report.see_instance(name, res)
                pending = res
                if res['status'] in ('ok', 'override'):
                    line = m.group(1) + res['lib_id'] + m.group(3)
                    report.lib_id_rewrites += 1
                # Arm variant refinement (only for 'ok' status with variants on).
                if res['status'] == 'ok' and eagle_parts is not None:
                    libid_idx = len(out)
                    pending_base = name
                    pending_nick = res['nickname']
                    pending_stem = res['stem']
                else:
                    libid_idx = None
            else:
                pending = None
                libid_idx = None
            out.append(line)
            continue

        # Reference property -- trigger variant refinement
        if libid_idx is not None:
            m = _REF_RE.match(line)
            if m:
                _refine_to_variant(m.group(1), pending_base, pending_nick,
                                   pending_stem, resolver, eagle_parts,
                                   out, libid_idx, report)
                libid_idx = None
                pending_base = pending_nick = pending_stem = None
                out.append(line)
                continue

        # Footprint property
        if pending is not None:
            m = _FP_RE.match(line)
            if m:
                if pending.get('footprint'):
                    line = m.group(1) + pending['footprint'] + m.group(3)
                    report.footprint_rewrites += 1
                pending = None
                out.append(line)
                continue

        out.append(line)
    return '\n'.join(out)


def print_report(report, import_nick, do_variants):
    groups = collections.defaultdict(list)
    for name, res in report.symbols.items():
        groups[res['status']].append(name)
    total = sum(report.instances.values())

    print("\n" + "=" * 68)
    print(f"Resolution report  (import library: {import_nick})")
    print(f"Variant mapping: {'enabled' if do_variants else 'skipped (--no-variants)'}")
    print("=" * 68)
    print(f"Placed symbols: {len(report.symbols)} unique, {total} instances")

    if groups['ok']:
        print(f"\nResolved ({len(groups['ok'])}):")
        for name in sorted(groups['ok']):
            res = report.symbols[name]
            print(f"  {name} (x{report.instances[name]})  ->  {res['lib_id']}")
            if res.get('footprint'):
                print(f"      footprint -> {res['footprint']}")
            elif res.get('fp_warning'):
                print(f"      footprint: WARNING - {res['fp_warning']} "
                      f"(left unchanged)")
            else:
                print(f"      footprint: none in library (left unchanged)")

    if groups['override']:
        print(f"\nOverrides ({len(groups['override'])}):")
        for name in sorted(groups['override']):
            print(f"  {name} (x{report.instances[name]})  ->  "
                  f"{report.symbols[name]['lib_id']}")

    if do_variants and report.repointed:
        print(f"\nRefined to variants ({report.total_repointed} instances, "
              f"{len(report.repointed)} distinct):")
        for (base, variant), count in sorted(report.repointed.items()):
            print(f"  {base}  ->  {variant}   (x{count})")

    if do_variants:
        print(f"\nLeft as the base symbol (no variant):")
        print(f"  no technology on the EAGLE part : {report.no_technology}")
        print(f"  not found in the EAGLE schematic: {report.no_eagle_part}"
              f"   (power symbols, mounting holes, etc.)")

    if groups['ambiguous']:
        print(f"\n*** AMBIGUOUS ({len(groups['ambiguous'])}) - left unchanged ***")
        for name in sorted(groups['ambiguous']):
            print(f"  {name} (x{report.instances[name]}) - in: "
                  f"{', '.join(report.symbols[name]['libs'])}")

    if groups['unresolved']:
        print(f"\n*** UNRESOLVED ({len(groups['unresolved'])}) - left unchanged ***")
        for name in sorted(groups['unresolved']):
            print(f"  {name} (x{report.instances[name]})")

    if report.base_mismatch:
        print(f"\n*** BASE MISMATCH ({len(report.base_mismatch)}) - left unchanged ***")
        for refdes, ib, eb in report.base_mismatch:
            print(f"  {refdes}: instance base '{ib}' != EAGLE '{eb}'")

    if report.variant_missing:
        print(f"\n*** VARIANT NOT IN LIBRARY ({len(report.variant_missing)}) ***")
        for refdes, want in report.variant_missing:
            print(f"  {refdes}: wanted {want}")

    summary = (f"\nRewrites: {report.lib_id_rewrites} lib_id, "
               f"{report.footprint_rewrites} footprint, "
               f"{report.cache_rewrites} cache keys")
    if do_variants:
        summary += f", {report.total_repointed} variant refinements"
    print(summary)


def _resolve_table_path(explicit, kind):
    path = explicit or find_global_lib_table(kind)
    if not path:
        raise SystemExit(f"ERROR: no {kind} found; pass --{kind} explicitly.")
    if not Path(path).is_file():
        raise SystemExit(f"ERROR: {kind} not found at {path}")
    return path


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sch-dir', default='.',
                        help='folder with the .kicad_sch files (default: current directory)')
    parser.add_argument('--lib-dir', default='.',
                        help='folder with the migrated .kicad_sym files (default: cwd)')
    parser.add_argument('--sym-lib-table',
                        help='KiCAD sym-lib-table (default: global, newest version)')
    parser.add_argument('--fp-lib-table',
                        help='KiCAD fp-lib-table (default: global, newest version)')
    parser.add_argument('--import-lib',
                        help='import library nickname to remap (default: auto-detect)')
    parser.add_argument('--eagle-sch',
                        help='original EAGLE .sch for variant refinement '
                             '(default: the .sch in --sch-dir)')
    parser.add_argument('--no-variants', action='store_true',
                        help='skip the base->variant refinement step')
    parser.add_argument('--dry-run', action='store_true',
                        help='report only; do not modify any files')
    args = parser.parse_args()

    sym_table = parse_lib_table(_resolve_table_path(args.sym_lib_table, 'sym-lib-table'))
    fp_table = parse_lib_table(_resolve_table_path(args.fp_lib_table, 'fp-lib-table'))
    print(f"Symbol libraries registered:    {len(sym_table)}")
    print(f"Footprint libraries registered: {len(fp_table)}")

    resolver = Resolver(sym_table, fp_table, args.lib_dir)
    print(f"Migrated symbol libraries loaded: {len(resolver.updaters)}")
    if not resolver.updaters:
        raise SystemExit("ERROR: no registered .kicad_sym libraries found in "
                         f"{os.path.abspath(args.lib_dir)}")

    sch_files = sorted(glob.glob(os.path.join(args.sch_dir, '*.kicad_sch')))
    if not sch_files:
        raise SystemExit("ERROR: no .kicad_sch files in "
                         f"{os.path.abspath(args.sch_dir)}")
    print(f"Schematic files: {len(sch_files)}")

    # Determine the import library nickname
    if args.import_lib:
        import_nick = args.import_lib
    else:
        candidates = detect_import_nicknames(sch_files, resolver.target_nicknames)
        if not candidates:
            raise SystemExit("Nothing to remap: the schematics use no "
                             "non-target symbol libraries.")
        if len(candidates) > 1:
            raise SystemExit("ERROR: multiple non-target libraries are used:\n  "
                             + "\n  ".join(candidates)
                             + "\nRe-run with --import-lib to choose one.")
        import_nick = candidates[0]
    print(f"Import library to remap: {import_nick}")

    # EAGLE source for variant refinement (unless skipped)
    eagle_parts = None
    if not args.no_variants:
        eagle_path = args.eagle_sch
        if not eagle_path:
            cands = sorted(glob.glob(os.path.join(args.sch_dir, '*.sch')))
            if len(cands) == 1:
                eagle_path = cands[0]
            elif not cands:
                raise SystemExit(
                    "ERROR: variant mapping is on but no EAGLE .sch found in "
                    f"{args.sch_dir}. Provide one with --eagle-sch, or pass "
                    "--no-variants to skip variant refinement.")
            else:
                raise SystemExit(
                    f"ERROR: multiple .sch files in {args.sch_dir} "
                    f"({len(cands)}); choose one with --eagle-sch.")
        eagle_parts = parse_eagle_schematic(eagle_path)
        with_tech = sum(1 for p in eagle_parts.values() if p['technology'])
        print(f"EAGLE schematic: {eagle_path}  "
              f"({len(eagle_parts)} parts, {with_tech} with a technology)")
    else:
        print("Variant mapping: skipped (--no-variants)")

    report = Report()
    new_text = {p: process_schematic(Path(p).read_text(encoding='utf-8'),
                                     resolver, import_nick, eagle_parts, report)
                for p in sch_files}
    print_report(report, import_nick, do_variants=not args.no_variants)

    if args.dry_run:
        print("\nDry run - no files changed.")
        return

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup = os.path.join(args.sch_dir, f'project_backup_{stamp}')
    os.makedirs(backup, exist_ok=True)
    for p in sch_files:
        shutil.copy2(p, os.path.join(backup, os.path.basename(p)))
    print(f"\nBacked up {len(sch_files)} schematic(s) to {backup}")

    for p in sch_files:
        Path(p).write_text(new_text[p], encoding='utf-8')
    print(f"Rewrote {len(sch_files)} schematic(s).")
    print("\nNext: open the project in KiCAD and run\n"
          "  Tools -> Update Symbols from Library  (update all symbols)\n"
          "to rebuild the lib_symbols cache and pull each variant's MPN and "
          "fields.\nThe re-pointed symbols will show as out of sync until you "
          "do -- that is\nexpected; the update reconciles them.")


if __name__ == '__main__':
    main()
