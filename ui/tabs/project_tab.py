import glob
import os
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from eagle_kicad_project import (Resolver, Report, process_schematic,
                                   detect_import_nicknames,
                                   parse_eagle_schematic, print_report,
                                   find_global_lib_table, parse_lib_table,
                                   SYMBOL_OVERRIDES)
from ui.config import load as load_config, save as save_config
from ui.log_capture import LogCapture
from ui.report import build_project_report


class ProjectTab(ctk.CTkFrame):
    def __init__(self, master, status_callback=None):
        super().__init__(master)
        self.status_callback = status_callback
        self.running = False
        self.log_capture = None
        self._build_ui()
        self._load_settings()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(4, weight=1)

        # --- Directories ---
        frame_dirs = ctk.CTkFrame(self)
        frame_dirs.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        frame_dirs.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_dirs, text='Project Directories',
                      font=ctk.CTkFont(size=14, weight='bold')).grid(
                          row=0, column=0, columnspan=3, sticky='w', padx=5, pady=(5, 5))

        ctk.CTkLabel(frame_dirs, text='Sch dir:').grid(
            row=1, column=0, padx=5, pady=2, sticky='w')
        self._sch_dir_entry = ctk.CTkEntry(frame_dirs)
        self._sch_dir_entry.grid(row=1, column=1, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_dirs, text='Browse...', width=80,
                       command=lambda: self._browse_dir('_sch_dir_entry')).grid(
                           row=1, column=2, padx=5, pady=2)

        ctk.CTkLabel(frame_dirs, text='Lib dir:').grid(
            row=2, column=0, padx=5, pady=2, sticky='w')
        self._lib_dir_entry = ctk.CTkEntry(frame_dirs)
        self._lib_dir_entry.grid(row=2, column=1, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_dirs, text='Browse...', width=80,
                       command=lambda: self._browse_dir('_lib_dir_entry')).grid(
                           row=2, column=2, padx=5, pady=2)

        ctk.CTkLabel(frame_dirs, text='Eagle .sch:').grid(
            row=3, column=0, padx=5, pady=2, sticky='w')
        self._eagle_sch_entry = ctk.CTkEntry(frame_dirs)
        self._eagle_sch_entry.grid(row=3, column=1, sticky='ew', padx=5, pady=2)
        frame_btn = ctk.CTkFrame(frame_dirs, fg_color='transparent')
        frame_btn.grid(row=3, column=2, padx=5, pady=2)
        ctk.CTkButton(frame_btn, text='Browse...', width=80,
                       command=self._browse_eagle_sch).pack(side='left', padx=(0, 3))
        ctk.CTkButton(frame_btn, text='Auto', width=60,
                       command=self._auto_eagle_sch).pack(side='left')

        # --- Options ---
        frame_opts = ctk.CTkFrame(self)
        frame_opts.grid(row=1, column=0, sticky='nsew', padx=10, pady=(5, 0))
        frame_opts.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_opts, text='Options',
                      font=ctk.CTkFont(size=14, weight='bold')).grid(
                          row=0, column=0, columnspan=4, sticky='w', padx=5, pady=(5, 2))

        ctk.CTkLabel(frame_opts, text='Sym lib table:').grid(
            row=1, column=0, padx=5, pady=2, sticky='w')
        self._sym_table_entry = ctk.CTkEntry(frame_opts)
        self._sym_table_entry.grid(row=1, column=1, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_opts, text='Auto', width=60,
                       command=lambda: self._auto_table('_sym_table_entry',
                                                        'sym-lib-table')).grid(
                                                            row=1, column=2, padx=5, pady=2)

        ctk.CTkLabel(frame_opts, text='FP lib table:').grid(
            row=2, column=0, padx=5, pady=2, sticky='w')
        self._fp_table_entry = ctk.CTkEntry(frame_opts)
        self._fp_table_entry.grid(row=2, column=1, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_opts, text='Auto', width=60,
                       command=lambda: self._auto_table('_fp_table_entry',
                                                        'fp-lib-table')).grid(
                                                            row=2, column=2, padx=5, pady=2)

        ctk.CTkLabel(frame_opts, text='Import lib:').grid(
            row=3, column=0, padx=5, pady=2, sticky='w')
        self._import_lib_entry = ctk.CTkEntry(frame_opts)
        self._import_lib_entry.grid(row=3, column=1, sticky='ew', padx=5, pady=2)
        ctk.CTkLabel(frame_opts, text='(leave empty for auto-detect)').grid(
            row=3, column=2, padx=5, pady=2, sticky='w')

        cb_frame = ctk.CTkFrame(frame_opts, fg_color='transparent')
        cb_frame.grid(row=4, column=0, columnspan=3, sticky='w', padx=5, pady=2)
        self._dry_run_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(cb_frame, text='Dry-run',
                         variable=self._dry_run_var).pack(side='left', padx=(0, 10))
        self._no_variants_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(cb_frame, text='Skip variants (--no-variants)',
                         variable=self._no_variants_var).pack(side='left')

        # --- Run button ---
        self._run_btn = ctk.CTkButton(
            self, text='▶ Run Project Remapping',
            font=ctk.CTkFont(size=14, weight='bold'),
            height=36, command=self._run_remapping)
        self._run_btn.grid(row=2, column=0, padx=10, pady=(5, 0), sticky='ew')

        # --- Quick status ---
        self._status_frame = ctk.CTkFrame(self)
        self._status_frame.grid(row=3, column=0, sticky='nsew', padx=10, pady=(2, 0))
        self._sch_count_label = ctk.CTkLabel(self._status_frame, text='', font=ctk.CTkFont(size=12))
        self._sch_count_label.pack(side='left', padx=10, pady=2)

        # --- Log output ---
        frame_log = ctk.CTkFrame(self)
        frame_log.grid(row=4, column=0, sticky='nsew', padx=10, pady=(5, 5))
        frame_log.grid_rowconfigure(1, weight=1)
        frame_log.grid_columnconfigure(0, weight=1)

        log_header = ctk.CTkFrame(frame_log)
        log_header.grid(row=0, column=0, sticky='ew', padx=5, pady=(5, 0))
        log_header.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(log_header, text='Log',
                      font=ctk.CTkFont(size=13, weight='bold')).grid(
                          row=0, column=0, padx=5, sticky='w')
        ctk.CTkButton(log_header, text='Clear Log', width=80,
                       command=self._clear_log).grid(
                           row=0, column=1, padx=5, sticky='e')
        ctk.CTkButton(log_header, text='Copy Log', width=80,
                       command=self._copy_log).grid(
                           row=0, column=2, padx=5, sticky='e')

        self._log_text = ctk.CTkTextbox(frame_log, wrap='word')
        self._log_text.grid(row=1, column=0, sticky='nsew', padx=5, pady=(2, 5))

        self._summary_label = ctk.CTkLabel(
            frame_log, text='', font=ctk.CTkFont(size=12))
        self._summary_label.grid(row=2, column=0, sticky='ew', padx=5, pady=(0, 5))

        # Auto-refresh sch count when dir changes
        self._sch_dir_entry.bind('<KeyRelease>', lambda e: self._refresh_sch_count())

    def _refresh_sch_count(self):
        d = self._sch_dir_entry.get().strip()
        if d and Path(d).is_dir():
            files = glob.glob(os.path.join(d, '*.kicad_sch'))
            self._sch_count_label.configure(
                text=f'{len(files)} .kicad_sch file(s) found')
        else:
            self._sch_count_label.configure(text='')

    def _browse_dir(self, attr):
        path = filedialog.askdirectory(title='Select directory')
        if path:
            getattr(self, attr).delete(0, 'end')
            getattr(self, attr).insert(0, path)
            self._refresh_sch_count()

    def _browse_eagle_sch(self):
        path = filedialog.askopenfilename(
            title='Select EAGLE .sch file',
            filetypes=[('EAGLE Schematic', '*.sch'), ('All Files', '*.*')])
        if path:
            self._eagle_sch_entry.delete(0, 'end')
            self._eagle_sch_entry.insert(0, path)

    def _auto_eagle_sch(self):
        d = self._sch_dir_entry.get().strip()
        if not d or not Path(d).is_dir():
            messagebox.showwarning('No Directory',
                                    'Set a schematic directory first.')
            return
        cands = sorted(glob.glob(os.path.join(d, '*.sch')))
        if len(cands) == 1:
            self._eagle_sch_entry.delete(0, 'end')
            self._eagle_sch_entry.insert(0, cands[0])
        elif not cands:
            messagebox.showwarning('Not Found',
                                    'No .sch files in the directory.')
        else:
            messagebox.showinfo('Multiple Found',
                                 f'{len(cands)} .sch files found.\n'
                                 'Please select one manually.')

    def _auto_table(self, attr, table_name):
        path = find_global_lib_table(table_name)
        if path:
            getattr(self, attr).delete(0, 'end')
            getattr(self, attr).insert(0, path)
            self._log(f'Auto-detected {table_name}: {path}')
        else:
            messagebox.showwarning('Not Found',
                                    f'No global {table_name} found.')

    def _run_remapping(self):
        if self.running:
            return

        sch_dir = self._sch_dir_entry.get().strip()
        if not sch_dir or not Path(sch_dir).is_dir():
            messagebox.showwarning('Invalid Directory',
                                    'Please select a valid schematic directory.')
            return

        self.running = True
        self._run_btn.configure(state='disabled', text='⏳ Running...')
        self._clear_log()
        self._summary_label.configure(text='')

        cfg = {
            'sch_dir': sch_dir,
            'lib_dir': self._lib_dir_entry.get().strip() or sch_dir,
            'sym_table_path': self._sym_table_entry.get().strip() or None,
            'fp_table_path': self._fp_table_entry.get().strip() or None,
            'import_lib': self._import_lib_entry.get().strip() or None,
            'eagle_sch': self._eagle_sch_entry.get().strip() or None,
            'no_variants': self._no_variants_var.get(),
            'dry_run': self._dry_run_var.get(),
        }

        self.log_capture = LogCapture(self._log)
        self.log_capture.start()

        def run():
            try:
                self._run_remapping_impl(cfg)
            finally:
                self.log_capture.stop()
                self.after(0, self._on_complete)

        threading.Thread(target=run, daemon=True).start()

    def _run_remapping_impl(self, cfg):
        import sys as _sys

        try:
            # Resolve lib tables
            sym_table_path = cfg['sym_table_path'] or find_global_lib_table('sym-lib-table')
            if not sym_table_path or not Path(sym_table_path).is_file():
                print('ERROR: sym-lib-table not found. Specify one or use Auto.')
                return
            fp_table_path = cfg['fp_table_path'] or find_global_lib_table('fp-lib-table')
            if not fp_table_path or not Path(fp_table_path).is_file():
                print('ERROR: fp-lib-table not found. Specify one or use Auto.')
                return

            sym_table = parse_lib_table(sym_table_path)
            fp_table = parse_lib_table(fp_table_path)
            print(f'Symbol libraries registered: {len(sym_table)}')
            print(f'Footprint libraries registered: {len(fp_table)}')

            # Build resolver
            resolver = Resolver(sym_table, fp_table, cfg['lib_dir'])
            print(f'Migrated symbol libraries loaded: {len(resolver.updaters)}')
            if not resolver.updaters:
                print('ERROR: no registered .kicad_sym libraries found.')
                return

            # Find sch files
            sch_files = sorted(glob.glob(
                os.path.join(cfg['sch_dir'], '*.kicad_sch')))
            if not sch_files:
                print('ERROR: no .kicad_sch files found.')
                return
            print(f'Schematic files: {len(sch_files)}')

            # Detect import lib
            import_nick = cfg['import_lib']
            if not import_nick:
                candidates = detect_import_nicknames(
                    sch_files, resolver.target_nicknames)
                if not candidates:
                    print('Nothing to remap: no non-target libraries used.')
                    return
                if len(candidates) > 1:
                    print(f'ERROR: multiple import libraries found: '
                          f'{", ".join(candidates)}')
                    return
                import_nick = candidates[0]
            print(f'Import library to remap: {import_nick}')

            # Parse EAGLE sch for variants
            eagle_parts = None
            if not cfg['no_variants']:
                eagle_path = cfg['eagle_sch']
                if not eagle_path:
                    cands = sorted(glob.glob(
                        os.path.join(cfg['sch_dir'], '*.sch')))
                    if len(cands) == 1:
                        eagle_path = cands[0]
                    elif not cands:
                        print('ERROR: no EAGLE .sch found. '
                              'Use --eagle-sch or --no-variants.')
                        return
                    else:
                        print('ERROR: multiple .sch files found. '
                              'Specify one with --eagle-sch.')
                        return
                eagle_parts = parse_eagle_schematic(eagle_path)
                with_tech = sum(
                    1 for p in eagle_parts.values() if p['technology'])
                print(f'EAGLE schematic: {eagle_path}  '
                      f'({len(eagle_parts)} parts, '
                      f'{with_tech} with a technology)')
            else:
                print('Variant mapping: skipped')

            # Process
            report = Report()
            new_texts = {}
            for p in sch_files:
                text = Path(p).read_text(encoding='utf-8')
                new_texts[p] = process_schematic(
                    text, resolver, import_nick, eagle_parts, report)

            # Print report to captured stdout
            print_report(report, import_nick,
                         do_variants=not cfg['no_variants'])

            if cfg['dry_run']:
                print('\nDry run - no files changed.')
                return

            # Backup and write
            from datetime import datetime
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            backup = os.path.join(cfg['sch_dir'], f'project_backup_{stamp}')
            import shutil
            os.makedirs(backup, exist_ok=True)
            for p in sch_files:
                shutil.copy2(p, os.path.join(backup, os.path.basename(p)))
            print(f'\nBacked up {len(sch_files)} schematic(s) to {backup}')

            for p in sch_files:
                Path(p).write_text(new_texts[p], encoding='utf-8')
            print(f'Rewrote {len(sch_files)} schematic(s).')

            print('\nNext: open the project in KiCAD and run\n'
                  '  Tools → Update Symbols from Library\n'
                  'to rebuild the lib_symbols cache.')

            self._report_html = build_project_report(
                report, import_nick, len(sch_files), cfg['dry_run'])

        except Exception as e:
            print(f'ERROR: {e}')
            import traceback
            traceback.print_exc()

    def _on_complete(self):
        self.running = False
        self._run_btn.configure(state='normal', text='▶ Run Project Remapping')
        self._summary_label.configure(text='Done.')

        if hasattr(self, '_report_html') and self._report_html:
            from ui.dialogs.report_dialog import show_report
            show_report(self, 'Project Remapping Report', self._report_html)

    def _log(self, text):
        self._log_text.insert('end', text)
        self._log_text.see('end')

    def _clear_log(self):
        self._log_text.delete('1.0', 'end')

    def _copy_log(self):
        text = self._log_text.get('1.0', 'end')
        if text.strip():
            self.clipboard_clear()
            self.clipboard_append(text)

    def _load_settings(self):
        cfg = load_config()
        self._sch_dir_entry.insert(0, cfg.get('last_sch_dir', ''))
        self._lib_dir_entry.insert(0, cfg.get('last_lib_dir', ''))
        self._eagle_sch_entry.insert(0, cfg.get('last_eagle_sch', ''))
        self._sym_table_entry.insert(0, cfg.get('last_sym_lib_table', ''))
        self._fp_table_entry.insert(0, cfg.get('last_fp_lib_table', ''))
        self._import_lib_entry.insert(0, cfg.get('last_import_lib', ''))
        self._refresh_sch_count()

    def save_settings(self):
        cfg = load_config()
        cfg['last_sch_dir'] = self._sch_dir_entry.get().strip()
        cfg['last_lib_dir'] = self._lib_dir_entry.get().strip()
        cfg['last_eagle_sch'] = self._eagle_sch_entry.get().strip()
        cfg['last_sym_lib_table'] = self._sym_table_entry.get().strip()
        cfg['last_fp_lib_table'] = self._fp_table_entry.get().strip()
        cfg['last_import_lib'] = self._import_lib_entry.get().strip()
        save_config(cfg)
