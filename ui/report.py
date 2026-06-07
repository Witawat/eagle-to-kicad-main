from datetime import datetime


def build_library_report(processed, added, skipped, not_found,
                          fp_normalized, errors, pairs, dry_run):
    total = len(pairs)
    html = f'''<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Library Migration Report</title>
<style>
  body {{ font-family: -apple-system, 'Segoe UI', sans-serif; max-width: 800px;
         margin: 2em auto; padding: 0 1em; color: #1a1a1a; }}
  h1 {{ color: #2a6d2a; border-bottom: 2px solid #2a6d2a; padding-bottom: 0.3em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1em 0; }}
  th, td {{ text-align: left; padding: 0.5em; border-bottom: 1px solid #ddd; }}
  th {{ background: #f0f0f0; }}
  .ok {{ color: #2a6d2a; }} .warn {{ color: #b8860b; }} .err {{ color: #c0392b; }}
  .summary {{ background: #f8f8f8; padding: 1em; border-radius: 6px; }}
</style></head>
<body>
<h1>Library Migration Report</h1>
<p>Run: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {"DRY RUN" if dry_run else "Live"}</p>
<div class="summary">
  <p><strong>Libraries processed:</strong> {processed} / {total}</p>
  <p><strong>Attributes added:</strong> {added}</p>
  <p><strong>Attributes skipped:</strong> {skipped}</p>
  <p><strong>Symbols not found:</strong> {not_found}</p>
  <p><strong>Footprint refs normalized:</strong> {fp_normalized}</p>
</div>
'''

    if errors:
        html += '<h2>Errors</h2><ul>'
        for e in errors:
            html += f'<li class="err">{e}</li>'
        html += '</ul>'

    html += '<h2>Files</h2><table><tr><th>EAGLE .lbr</th><th>.kicad_sym</th></tr>'
    for lbr, sym in pairs:
        status = '✓' if sym else '⚠ missing'
        html += f'<tr><td>{lbr}</td><td class="{"ok" if sym else "warn"}">{status}</td></tr>'
    html += '</table></body></html>'
    return html


def build_project_report(report, import_nick, file_count, dry_run):
    html = f'''<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Project Remapping Report</title>
<style>
  body {{ font-family: -apple-system, 'Segoe UI', sans-serif; max-width: 800px;
         margin: 2em auto; padding: 0 1em; color: #1a1a1a; }}
  h1 {{ color: #2a6d2a; border-bottom: 2px solid #2a6d2a; padding-bottom: 0.3em; }}
  table {{ border-collapse: collapse; width: 100%; margin: 1em 0; }}
  th, td {{ text-align: left; padding: 0.5em; border-bottom: 1px solid #ddd; }}
  th {{ background: #f0f0f0; }}
  .ok {{ color: #2a6d2a; }} .warn {{ color: #b8860b; }} .err {{ color: #c0392b; }}
  .summary {{ background: #f8f8f8; padding: 1em; border-radius: 6px; }}
</style></head>
<body>
<h1>Project Remapping Report</h1>
<p>Run: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | {"DRY RUN" if dry_run else "Live"}</p>
<div class="summary">
  <p><strong>Import library:</strong> {import_nick}</p>
  <p><strong>Schematic files:</strong> {file_count}</p>
  <p><strong>lib_id rewrites:</strong> {report.lib_id_rewrites}</p>
  <p><strong>Footprint rewrites:</strong> {report.footprint_rewrites}</p>
  <p><strong>Cache key rewrites:</strong> {report.cache_rewrites}</p>
  <p><strong>Variant refinements:</strong> {report.total_repointed}</p>
</div>
'''

    if report.repointed:
        html += '<h2>Variant Refinements</h2><table><tr><th>Base</th><th>Variant</th><th>Count</th></tr>'
        for (base, variant), count in sorted(report.repointed.items()):
            html += f'<tr><td>{base}</td><td>{variant}</td><td>{count}</td></tr>'
        html += '</table>'

    if report.base_mismatch:
        html += '<h2>Base Mismatches</h2><ul>'
        for refdes, ib, eb in report.base_mismatch:
            html += f'<li class="err">{refdes}: instance "{ib}" ≠ EAGLE "{eb}"</li>'
        html += '</ul>'

    if report.variant_missing:
        html += '<h2>Variants Not in Library</h2><ul>'
        for refdes, want in report.variant_missing:
            html += f'<li class="warn">{refdes}: wanted {want}</li>'
        html += '</ul>'

    if getattr(report, 'symbols', None):
        resolved = [n for n, r in report.symbols.items() if r.get('status') == 'ok']
        unresolved = [n for n, r in report.symbols.items() if r.get('status') == 'unresolved']
        ambiguous = [n for n, r in report.symbols.items() if r.get('status') == 'ambiguous']
        overrides = [n for n, r in report.symbols.items() if r.get('status') == 'override']
        html += '<h2>Symbols</h2><table><tr><th>Status</th><th>Count</th></tr>'
        html += f'<tr><td class="ok">Resolved</td><td>{len(resolved)}</td></tr>'
        html += f'<tr><td class="ok">Override</td><td>{len(overrides)}</td></tr>'
        html += f'<tr><td class="warn">Unresolved</td><td>{len(unresolved)}</td></tr>'
        html += f'<tr><td class="err">Ambiguous</td><td>{len(ambiguous)}</td></tr>'
        html += '</table>'

    html += '</body></html>'
    return html
