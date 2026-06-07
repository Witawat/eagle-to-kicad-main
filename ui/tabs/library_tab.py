import glob
import os
import threading
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from eagle_kicad_library import (EagleLibraryParser, MigrationOrchestrator,
                                  parse_lib_table, find_global_lib_table,
                                  footprint_names_in)
from ui.config import load as load_config, save as save_config
from ui.log_capture import LogCapture
from ui.report import build_library_report


class LibraryTab(ctk.CTkFrame):
    def __init__(self, master, status_callback=None):
        super().__init__(master)
        self.status_callback = status_callback
        self.pairs = []
        self.running = False
        self.log_capture = None
        self._build_ui()
        self._load_settings()

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # --- File selection ---
        frame_files = ctk.CTkFrame(self)
        frame_files.grid(row=0, column=0, sticky='nsew', padx=10, pady=(10, 0))
        frame_files.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_files, text='EAGLE Libraries',
                      font=ctk.CTkFont(size=14, weight='bold')).grid(
                          row=0, column=0, columnspan=3, sticky='w', padx=5, pady=(5, 5))

        ctk.CTkButton(frame_files, text='Add .lbr Files...',
                       command=self._add_lbr_files).grid(
                           row=1, column=0, padx=5, pady=2, sticky='ew')
        ctk.CTkButton(frame_files, text='Remove Selected',
                       command=self._remove_selected).grid(
                           row=1, column=1, padx=5, pady=2, sticky='ew')
        ctk.CTkButton(frame_files, text='Clear All',
                       command=self._clear_all).grid(
                           row=1, column=2, padx=5, pady=2, sticky='ew')

        self._files_listbox = ctk.CTkTextbox(frame_files, height=100, wrap='none')
        self._files_listbox.grid(row=2, column=0, columnspan=3, sticky='nsew',
                                  padx=5, pady=(2, 5))
        self._files_listbox.configure(state='disabled')

        # --- Options ---
        frame_opts = ctk.CTkFrame(self)
        frame_opts.grid(row=1, column=0, sticky='nsew', padx=10, pady=(5, 0))
        frame_opts.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame_opts, text='Options',
                      font=ctk.CTkFont(size=14, weight='bold')).grid(
                          row=0, column=0, columnspan=4, sticky='w', padx=5, pady=(5, 2))

        self._dry_run_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(frame_opts, text='Dry-run', variable=self._dry_run_var).grid(
            row=1, column=0, padx=5, pady=2, sticky='w')

        self._verbose_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(frame_opts, text='Verbose', variable=self._verbose_var).grid(
            row=1, column=1, padx=5, pady=2, sticky='w')

        self._overwrite_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(frame_opts, text='Overwrite', variable=self._overwrite_var).grid(
            row=1, column=2, padx=5, pady=2, sticky='w')

        ctk.CTkLabel(frame_opts, text='Symbol map:').grid(
            row=2, column=0, padx=5, pady=2, sticky='w')
        self._symbol_map_entry = ctk.CTkEntry(frame_opts)
        self._symbol_map_entry.grid(row=2, column=1, columnspan=2, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_opts, text='Browse...', width=80,
                       command=self._browse_symbol_map).grid(
                           row=2, column=3, padx=5, pady=2)

        ctk.CTkLabel(frame_opts, text='FP lib table:').grid(
            row=3, column=0, padx=5, pady=2, sticky='w')
        self._fp_table_entry = ctk.CTkEntry(frame_opts)
        self._fp_table_entry.grid(row=3, column=1, columnspan=2, sticky='ew', padx=5, pady=2)
        ctk.CTkButton(frame_opts, text='Auto', width=80,
                       command=self._auto_fp_table).grid(
                           row=3, column=3, padx=5, pady=2)

        # --- Run button ---
        self._run_btn = ctk.CTkButton(
            self, text='▶ Run Library Migration',
            font=ctk.CTkFont(size=14, weight='bold'),
            height=36, command=self._run_migration)
        self._run_btn.grid(row=2, column=0, padx=10, pady=(5, 0), sticky='ew')

        # --- Log output ---
        frame_log = ctk.CTkFrame(self)
        frame_log.grid(row=3, column=0, sticky='nsew', padx=10, pady=(5, 5))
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

        # Summary bar
        self._summary_label = ctk.CTkLabel(
            frame_log, text='', font=ctk.CTkFont(size=12))
        self._summary_label.grid(row=2, column=0, sticky='ew', padx=5, pady=(0, 5))

    # ---- file management ----

    def _add_lbr_files(self):
        files = filedialog.askopenfilenames(
            title='Select EAGLE .lbr files',
            filetypes=[('EAGLE Library', '*.lbr'), ('All Files', '*.*')])
        if not files:
            return
        for f in files:
            p = Path(f)
            sym = p.with_suffix('.kicad_sym')
            status = '✓' if sym.is_file() else '⚠ no .kicad_sym'
            pair = (str(p), str(sym) if sym.is_file() else '')
            if pair not in self.pairs:
                self.pairs.append(pair)
        self._refresh_list()

    def _remove_selected(self):
        try:
            sel = self._files_listbox.get('sel.first', 'sel.last')
        except Exception:
            return
        if not sel:
            return
        lines = self._files_listbox.get('1.0', 'end').strip().splitlines()
        for line in lines:
            if sel.strip() in line:
                idx = lines.index(line)
                if 0 <= idx < len(self.pairs):
                    self.pairs.pop(idx)
                break
        self._refresh_list()

    def _clear_all(self):
        self.pairs.clear()
        self._refresh_list()

    def _refresh_list(self):
        self._files_listbox.configure(state='normal')
        self._files_listbox.delete('1.0', 'end')
        for lbr, sym in self.pairs:
            lbl = Path(lbr).name
            status = '✓' if sym else '⚠ no .kicad_sym'
            self._files_listbox.insert('end', f'{status}  {lbl}\n')
        self._files_listbox.configure(state='disabled')

    # ---- options helpers ----

    def _browse_symbol_map(self):
        path = filedialog.askopenfilename(
            title='Select symbol map JSON',
            filetypes=[('JSON', '*.json'), ('All Files', '*.*')])
        if path:
            self._symbol_map_entry.delete(0, 'end')
            self._symbol_map_entry.insert(0, path)

    def _auto_fp_table(self):
        path = find_global_lib_table('fp-lib-table')
        if path:
            self._fp_table_entry.delete(0, 'end')
            self._fp_table_entry.insert(0, path)
            self._log(f'Auto-detected fp-lib-table: {path}')
        else:
            messagebox.showwarning('Not Found',
                                    'No global fp-lib-table found.')

    # ---- run ----

    def _run_migration(self):
        if self.running:
            return
        if not self.pairs:
            messagebox.showwarning('No Libraries', 'Add at least one .lbr file.')
            return

        self.running = True
        self._run_btn.configure(state='disabled', text='⏳ Running...')
        self._clear_log()
        self._summary_label.configure(text='')

        symbol_map_path = self._symbol_map_entry.get().strip()
        symbol_map = {}
        if symbol_map_path and Path(symbol_map_path).is_file():
            import json
            symbol_map = json.loads(Path(symbol_map_path).read_text(encoding='utf-8'))

        fp_table_path = self._fp_table_entry.get().strip() or None
        fp_table = None
        if fp_table_path:
            if Path(fp_table_path).is_file():
                fp_table = parse_lib_table(fp_table_path)

        dry_run = self._dry_run_var.get()
        verbose = self._verbose_var.get()
        overwrite = self._overwrite_var.get()

        self.log_capture = LogCapture(self._log)
        self.log_capture.start()

        def run():
            try:
                self._run_batch(symbol_map, verbose, overwrite, dry_run, fp_table)
            finally:
                self.log_capture.stop()
                self.after(0, self._on_complete)

        threading.Thread(target=run, daemon=True).start()

    def _run_batch(self, symbol_map, verbose, overwrite, dry_run, fp_table):
        total_added = 0
        total_skipped = 0
        total_not_found = 0
        total_fp = 0
        processed = 0
        errors = []

        for lbr_path, sym_path in self.pairs:
            if not sym_path:
                print(f'⊘ Skipped {Path(lbr_path).name}: no .kicad_sym found')
                continue
            print(f'\n{"=" * 60}')
            print(f'Processing: {Path(lbr_path).name} → {Path(sym_path).name}')
            print(f'{"=" * 60}')
            try:
                orch = MigrationOrchestrator(lbr_path, sym_path, symbol_map)
                added, skipped, nf = orch.migrate(
                    verbose=verbose or False,
                    errors_only=False,
                    skip_existing=not overwrite)
                print(f'\n  Attributes added: {added}')
                print(f'  Attributes skipped: {skipped}')
                print(f'  Symbols not found: {nf}')

                # Footprint normalization
                if fp_table:
                    stem = Path(sym_path).stem
                    nickname = fp_table.get(stem)
                    if nickname:
                        known = footprint_names_in(
                            Path(sym_path).with_name(stem + '.pretty'))
                        rewritten, unrecognized = \
                            orch.kicad_updater.normalize_footprint_library(
                                nickname, known)
                        print(f'  Footprint refs → {nickname}: {rewritten}')
                        total_fp += rewritten
                        if unrecognized:
                            print(f'  WARNING: not in .pretty: '
                                  f'{", ".join(sorted(unrecognized))}')
                    else:
                        print(f'  Footprint: {stem} not in fp-lib-table')
                else:
                    print(f'  Footprint: no fp-lib-table (skipped)')

                total_added += added
                total_skipped += skipped
                total_not_found += nf
                processed += 1

                if not dry_run:
                    orch.save_kicad()
                    print(f'  ✓ Saved {Path(sym_path).name}')
                else:
                    print(f'  (Dry-run)')

            except Exception as e:
                print(f'  ✗ Error: {e}')
                errors.append(str(e))

        print(f'\n{"=" * 60}')
        print(f'Batch complete: {processed} processed')
        if errors:
            print(f'Errors: {len(errors)}')
        print(f'Results: {total_added} added, {total_skipped} skipped, '
              f'{total_not_found} not found, {total_fp} footprints normalized')

        report = build_library_report(
            processed, total_added, total_skipped, total_not_found,
            total_fp, errors, self.pairs, dry_run)
        self._report_html = report

    def _on_complete(self):
        self.running = False
        self._run_btn.configure(state='normal', text='▶ Run Library Migration')

        total = sum(1 for _, s in self.pairs if s)
        self._summary_label.configure(
            text=f'Done. {total} library file(s) processed.')

        if hasattr(self, '_report_html') and self._report_html:
            from ui.dialogs.report_dialog import show_report
            show_report(self, 'Library Migration Report', self._report_html)

    # ---- log helpers ----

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

    # ---- settings ----

    def _load_settings(self):
        cfg = load_config()
        self._symbol_map_entry.insert(0, cfg.get('last_symbol_map', ''))
        self._fp_table_entry.insert(0, cfg.get('last_fp_lib_table', ''))

    def save_settings(self):
        cfg = load_config()
        cfg['last_symbol_map'] = self._symbol_map_entry.get().strip()
        cfg['last_fp_lib_table'] = self._fp_table_entry.get().strip()
        save_config(cfg)
