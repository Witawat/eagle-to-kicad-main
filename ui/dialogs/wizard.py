import glob
import os
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from eagle_kicad_library import (MigrationOrchestrator, parse_lib_table,
                                  find_global_lib_table, footprint_names_in)
from eagle_kicad_project import (Resolver, Report, process_schematic,
                                   detect_import_nicknames,
                                   parse_eagle_schematic, print_report)
from ui.config import load as load_config, save as save_config
from ui.log_capture import LogCapture
from ui.report import build_library_report, build_project_report


class WizardDialog(ctk.CTkToplevel):
    STEPS = ['Libraries', 'Project', 'Finish']

    def __init__(self, master):
        super().__init__(master)
        self.title('Migration Wizard')
        self.geometry('900x700')
        self.minsize(800, 600)
        self.transient(master)
        self.grab_set()

        self.step = 0
        self.log_capture = None
        self.running = False

        self.lib_pairs = []
        self.sch_dir = ''
        self.lib_dir = ''
        self.eagle_sch = ''

        self._build_ui()
        self._show_step(0)
        self._center_on_master()

    def _center_on_master(self):
        self.update_idletasks()
        mw, mh = self.master.winfo_width(), self.master.winfo_height()
        mx, my = self.master.winfo_x(), self.master.winfo_y()
        w, h = self.winfo_width(), self.winfo_height()
        x = mx + (mw - w) // 2
        y = my + (mh - h) // 2
        self.geometry(f'+{max(0,x)}+{max(0,y)}')

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._indicator = ctk.CTkFrame(self, height=50)
        self._indicator.grid(row=0, column=0, sticky='ew', padx=20, pady=(15, 5))
        self._steps_labels = []

        for i, label in enumerate(self.STEPS):
            f = ctk.CTkFrame(self._indicator, fg_color='transparent')
            f.pack(side='left', expand=True, fill='x')
            dot = ctk.CTkLabel(f, text='\u25cb', font=ctk.CTkFont(size=20), width=30)
            dot.pack()
            txt = ctk.CTkLabel(f, text=label, font=ctk.CTkFont(size=12))
            txt.pack()
            self._steps_labels.append((dot, txt))

        self._content = ctk.CTkFrame(self)
        self._content.grid(row=1, column=0, sticky='nsew', padx=20, pady=5)
        self._content.grid_columnconfigure(0, weight=1)
        self._content.grid_rowconfigure(0, weight=1)

        nav = ctk.CTkFrame(self, height=50)
        nav.grid(row=2, column=0, sticky='ew', padx=20, pady=(5, 15))
        nav.grid_columnconfigure(0, weight=1)

        self._back_btn = ctk.CTkButton(nav, text='\u2190 Back', width=100, command=self._go_back)
        self._back_btn.pack(side='left', padx=5)
        self._next_btn = ctk.CTkButton(nav, text='Next \u2192', width=100, command=self._go_next)
        self._next_btn.pack(side='right', padx=5)
        ctk.CTkButton(nav, text='Cancel', width=80, fg_color='gray40',
                       command=self.destroy).pack(side='right', padx=5)

    # ---- step navigation ----

    def _clear_content(self):
        for w in self._content.winfo_children():
            w.destroy()

    def _show_step(self, idx):
        self.step = idx
        self._clear_content()

        for i, (dot, txt) in enumerate(self._steps_labels):
            if i < idx:
                dot.configure(text='\u25cf', text_color='#2a6d2a')
            elif i == idx:
                dot.configure(text='\u25cf', text_color='#1a73e8')
            else:
                dot.configure(text='\u25cb', text_color='gray')

        self._back_btn.configure(state='normal' if idx > 0 else 'disabled')

        if idx == 0:
            self._build_step1()
        elif idx == 1:
            self._build_step2()
        elif idx == 2:
            self._build_step3()

    def _go_back(self):
        if self.step > 0:
            self._show_step(self.step - 1)

    def _go_next(self):
        if self.step == 0:
            self._run_library_step()
        elif self.step == 1:
            self._run_project_step()
        else:
            self.destroy()

    # ---- helpers ----

    def _wiz_log(self, text):
        self._wiz_log_text.insert('end', text)
        self._wiz_log_text.see('end')

    def _set_busy(self, busy):
        self.running = busy
        state = 'disabled' if busy else 'normal'
        self._next_btn.configure(state=state,
                                  text='\u23f3 Running...' if busy else 'Next \u2192')
        self._back_btn.configure(state=state if not busy else 'disabled' if self.step == 0 else 'disabled')

    # ---- Step 1: Library Migration ----

    def _build_step1(self):
        ctk.CTkLabel(self._content, text='Step 1: Migrate Libraries',
                      font=ctk.CTkFont(size=18, weight='bold')).pack(anchor='w', padx=10, pady=(10, 5))
        ctk.CTkLabel(self._content,
                      text='Select EAGLE .lbr files to migrate.\n'
                           'The script reads custom attributes and creates technology-variant symbols.',
                      justify='left', wraplength=700).pack(anchor='w', padx=10, pady=(0, 10))

        btn_frame = ctk.CTkFrame(self._content, fg_color='transparent')
        btn_frame.pack(fill='x', padx=10, pady=2)
        ctk.CTkButton(btn_frame, text='Add .lbr Files...',
                       command=self._wiz_add_lbr).pack(side='left', padx=(0, 5))
        ctk.CTkButton(btn_frame, text='Clear All',
                       command=self._wiz_clear_lbr).pack(side='left')

        self._wiz_file_list = ctk.CTkTextbox(self._content, height=100, wrap='none')
        self._wiz_file_list.pack(fill='x', padx=10, pady=5)
        self._wiz_file_list.configure(state='disabled')

        opts = ctk.CTkFrame(self._content, fg_color='transparent')
        opts.pack(fill='x', padx=10, pady=5)
        self._wiz_dry_run = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text='Dry-run', variable=self._wiz_dry_run).pack(side='left', padx=(0, 15))
        self._wiz_fp_path = ''
        ctk.CTkButton(opts, text='Auto-detect fp-lib-table',
                       command=self._wiz_auto_fp).pack(side='left')

        log_frame = ctk.CTkFrame(self._content)
        log_frame.pack(fill='both', expand=True, padx=10, pady=(5, 5))
        log_frame.grid_rowconfigure(1, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_frame, text='Output',
                      font=ctk.CTkFont(size=13, weight='bold')).grid(
                          row=0, column=0, sticky='w', padx=5, pady=(2, 0))
        self._wiz_log_text = ctk.CTkTextbox(log_frame, wrap='word')
        self._wiz_log_text.grid(row=1, column=0, sticky='nsew', padx=5, pady=(2, 5))

    def _wiz_add_lbr(self):
        files = filedialog.askopenfilenames(
            title='Select EAGLE .lbr files',
            filetypes=[('EAGLE Library', '*.lbr'), ('All Files', '*.*')])
        if not files:
            return
        for f in files:
            p = Path(f)
            sym = p.with_suffix('.kicad_sym')
            pair = (str(p), str(sym) if sym.is_file() else '')
            if pair not in self.lib_pairs:
                self.lib_pairs.append(pair)
        self._wiz_refresh_list()

    def _wiz_clear_lbr(self):
        self.lib_pairs.clear()
        self._wiz_refresh_list()

    def _wiz_refresh_list(self):
        self._wiz_file_list.configure(state='normal')
        self._wiz_file_list.delete('1.0', 'end')
        for lbr, sym in self.lib_pairs:
            status = '\u2713' if sym else '\u26a0 no .kicad_sym'
            self._wiz_file_list.insert('end', f'{status}  {Path(lbr).name}\n')
        self._wiz_file_list.configure(state='disabled')

    def _wiz_auto_fp(self):
        path = find_global_lib_table('fp-lib-table')
        if path:
            self._wiz_fp_path = path
            self._wiz_log('Auto-detected fp-lib-table\n')
        else:
            messagebox.showwarning('Not Found', 'No global fp-lib-table found.')

    def _run_library_step(self):
        if self.running:
            return
        if not self.lib_pairs:
            messagebox.showwarning('No Libraries', 'Add at least one .lbr file.')
            return

        self._set_busy(True)
        self._wiz_log_text.delete('1.0', 'end')

        fp_table = None
        if self._wiz_fp_path:
            fp_table = parse_lib_table(self._wiz_fp_path)

        pairs = list(self.lib_pairs)
        dry_run = self._wiz_dry_run.get()

        self.log_capture = LogCapture(self._wiz_log)
        self.log_capture.start()

        def run():
            import sys as _sys
            try:
                total_added = 0
                total_skipped = 0
                total_not_found = 0
                total_fp = 0
                processed = 0
                errors = []

                for lbr_path, sym_path in pairs:
                    if not sym_path:
                        print(f'\u2298 Skipped {Path(lbr_path).name}: no .kicad_sym')
                        continue
                    print(f'\n{"=" * 50}')
                    print(f'Processing: {Path(lbr_path).name}')
                    print(f'{"=" * 50}')
                    try:
                        orch = MigrationOrchestrator(lbr_path, sym_path, {})
                        added, skipped, nf = orch.migrate(
                            verbose=False, errors_only=False, skip_existing=True)
                        print(f'  Added: {added}  Skipped: {skipped}  Not found: {nf}')

                        if fp_table:
                            stem = Path(sym_path).stem
                            nickname = fp_table.get(stem)
                            if nickname:
                                known = footprint_names_in(
                                    Path(sym_path).with_name(stem + '.pretty'))
                                rewritten, unrecognized = \
                                    orch.kicad_updater.normalize_footprint_library(
                                        nickname, known)
                                print(f'  Footprint refs normalized: {rewritten}')
                                total_fp += rewritten
                        else:
                            print(f'  Footprint: no fp-lib-table')

                        total_added += added
                        total_skipped += skipped
                        total_not_found += nf
                        processed += 1

                        if not dry_run:
                            orch.save_kicad()
                            print(f'  \u2713 Saved')
                        else:
                            print(f'  (Dry-run)')

                    except Exception as e:
                        print(f'  \u2717 Error: {e}')
                        errors.append(str(e))

                print(f'\n{"=" * 50}')
                print(f'Complete: {processed} libraries processed')
                print(f'Results: {total_added} attrs added, {total_skipped} skipped, '
                      f'{total_not_found} not found, {total_fp} footprints')

                self._lib_report = build_library_report(
                    processed, total_added, total_skipped, total_not_found,
                    total_fp, errors, pairs, dry_run)

            finally:
                self.log_capture.stop()
                self.after(0, self._on_step_done)

        import threading
        threading.Thread(target=run, daemon=True).start()

    def _on_step_done(self):
        self._set_busy(False)
        if self.step == 0:
            self._show_step(1)
        elif self.step == 1:
            self._show_step(2)

    # ---- Step 2: Project Remapping ----

    def _build_step2(self):
        ctk.CTkLabel(self._content, text='Step 2: Remap Project',
                      font=ctk.CTkFont(size=18, weight='bold')).pack(
                          anchor='w', padx=10, pady=(10, 5))
        ctk.CTkLabel(self._content,
                      text='Point to your KiCad-imported project and the original EAGLE schematic.\n'
                           'The script remaps symbols to shared libraries and refines technology variants.',
                      justify='left', wraplength=700).pack(anchor='w', padx=10, pady=(0, 10))

        grid = ctk.CTkFrame(self._content, fg_color='transparent')
        grid.pack(fill='x', padx=10, pady=5)
        grid.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(grid, text='Sch dir:').grid(row=0, column=0, padx=5, pady=3, sticky='w')
        self._wiz_sch_dir = ctk.CTkEntry(grid)
        self._wiz_sch_dir.grid(row=0, column=1, sticky='ew', padx=5, pady=3)
        ctk.CTkButton(grid, text='Browse...', width=80,
                       command=lambda: self._wiz_browse('_wiz_sch_dir', is_dir=True)).grid(
                           row=0, column=2, padx=5, pady=3)

        ctk.CTkLabel(grid, text='Lib dir:').grid(row=1, column=0, padx=5, pady=3, sticky='w')
        self._wiz_lib_dir = ctk.CTkEntry(grid)
        self._wiz_lib_dir.grid(row=1, column=1, sticky='ew', padx=5, pady=3)
        ctk.CTkButton(grid, text='Browse...', width=80,
                       command=lambda: self._wiz_browse('_wiz_lib_dir', is_dir=True)).grid(
                           row=1, column=2, padx=5, pady=3)

        ctk.CTkLabel(grid, text='Eagle .sch:').grid(row=2, column=0, padx=5, pady=3, sticky='w')
        self._wiz_eagle_sch = ctk.CTkEntry(grid)
        self._wiz_eagle_sch.grid(row=2, column=1, sticky='ew', padx=5, pady=3)
        f = ctk.CTkFrame(grid, fg_color='transparent')
        f.grid(row=2, column=2, padx=5, pady=3)
        ctk.CTkButton(f, text='Browse...', width=80,
                       command=lambda: self._wiz_browse('_wiz_eagle_sch')).pack(side='left', padx=(0, 3))
        ctk.CTkButton(f, text='Auto', width=60,
                       command=self._wiz_auto_sch).pack(side='left')

        opts = ctk.CTkFrame(self._content, fg_color='transparent')
        opts.pack(fill='x', padx=10, pady=2)
        self._wiz_dry_run2 = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text='Dry-run', variable=self._wiz_dry_run2).pack(
            side='left', padx=(0, 15))

        log_frame = ctk.CTkFrame(self._content)
        log_frame.pack(fill='both', expand=True, padx=10, pady=(5, 5))
        log_frame.grid_rowconfigure(1, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_frame, text='Output',
                      font=ctk.CTkFont(size=13, weight='bold')).grid(
                          row=0, column=0, sticky='w', padx=5, pady=(2, 0))
        self._wiz_log_text2 = ctk.CTkTextbox(log_frame, wrap='word')
        self._wiz_log_text2.grid(row=1, column=0, sticky='nsew', padx=5, pady=(2, 5))

    def _wiz_browse(self, attr, is_dir=False):
        if is_dir:
            path = filedialog.askdirectory(title='Select directory')
        else:
            path = filedialog.askopenfilename(
                title='Select file',
                filetypes=[('EAGLE Schematic', '*.sch'), ('All Files', '*.*')])
        if path:
            getattr(self, attr).delete(0, 'end')
            getattr(self, attr).insert(0, path)

    def _wiz_auto_sch(self):
        d = self._wiz_sch_dir.get().strip()
        if not d or not Path(d).is_dir():
            messagebox.showwarning('No Directory', 'Set a schematic directory first.')
            return
        cands = sorted(glob.glob(os.path.join(d, '*.sch')))
        if len(cands) == 1:
            self._wiz_eagle_sch.delete(0, 'end')
            self._wiz_eagle_sch.insert(0, cands[0])
        elif not cands:
            messagebox.showwarning('Not Found', 'No .sch files in directory.')
        else:
            messagebox.showinfo('Multiple Found',
                                 f'{len(cands)} .sch files found.\nPick one manually.')

    def _run_project_step(self):
        if self.running:
            return

        sch_dir = self._wiz_sch_dir.get().strip()
        if not sch_dir or not Path(sch_dir).is_dir():
            messagebox.showwarning('Invalid', 'Set a valid schematic directory.')
            return

        self._set_busy(True)
        self._wiz_log_text2.delete('1.0', 'end')

        cfg = {
            'sch_dir': sch_dir,
            'lib_dir': self._wiz_lib_dir.get().strip() or sch_dir,
            'eagle_sch': self._wiz_eagle_sch.get().strip() or None,
            'no_variants': False,
            'dry_run': self._wiz_dry_run2.get(),
        }

        self.log_capture = LogCapture(self._wiz_log_text2)

        import typing

        def run():
            import sys as _sys
            self.log_capture.start()
            try:
                sym_table_path = find_global_lib_table('sym-lib-table')
                if not sym_table_path:
                    print('ERROR: sym-lib-table not found.')
                    return
                fp_table_path = find_global_lib_table('fp-lib-table')
                if not fp_table_path:
                    print('ERROR: fp-lib-table not found.')
                    return

                sym_table = parse_lib_table(sym_table_path)
                fp_table = parse_lib_table(fp_table_path)
                print(f'Symbol libs: {len(sym_table)}, Footprint libs: {len(fp_table)}')

                resolver = Resolver(sym_table, fp_table, cfg['lib_dir'])
                print(f'Migrated libs loaded: {len(resolver.updaters)}')
                if not resolver.updaters:
                    print('ERROR: no migrated libraries found.')
                    return

                sch_files = sorted(glob.glob(os.path.join(cfg['sch_dir'], '*.kicad_sch')))
                if not sch_files:
                    print('ERROR: no .kicad_sch files found.')
                    return
                print(f'Schematic files: {len(sch_files)}')

                candidates = detect_import_nicknames(sch_files, resolver.target_nicknames)
                if not candidates:
                    print('Nothing to remap.')
                    return
                if len(candidates) > 1:
                    print(f'ERROR: multiple import libraries: {", ".join(candidates)}')
                    return
                import_nick = candidates[0]
                print(f'Import library: {import_nick}')

                eagle_path = cfg['eagle_sch']
                eagle_parts = None
                if not cfg['no_variants']:
                    if not eagle_path:
                        cands = sorted(glob.glob(os.path.join(cfg['sch_dir'], '*.sch')))
                        if len(cands) == 1:
                            eagle_path = cands[0]
                    if eagle_path:
                        eagle_parts = parse_eagle_schematic(eagle_path)
                        with_tech = sum(1 for p in eagle_parts.values() if p['technology'])
                        print(f'EAGLE sch: {Path(eagle_path).name} '
                              f'({len(eagle_parts)} parts, {with_tech} with technology)')
                    else:
                        print('EAGLE .sch not found - variant refinement skipped.')

                report = Report()
                new_texts = {}
                for p in sch_files:
                    text = Path(p).read_text(encoding='utf-8')
                    new_texts[p] = process_schematic(
                        text, resolver, import_nick, eagle_parts, report)

                print_report(report, import_nick, do_variants=eagle_parts is not None)

                if cfg['dry_run']:
                    print('\nDry run - no changes.')
                    return

                from datetime import datetime
                import shutil
                stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                backup = os.path.join(cfg['sch_dir'], f'project_backup_{stamp}')
                os.makedirs(backup, exist_ok=True)
                for p in sch_files:
                    shutil.copy2(p, os.path.join(backup, os.path.basename(p)))
                print(f'\nBacked up to {backup}')

                for p in sch_files:
                    Path(p).write_text(new_texts[p], encoding='utf-8')
                print(f'Rewrote {len(sch_files)} schematic(s).')

                print('\nNext: Tools \u2192 Update Symbols from Library in KiCAD')

                self._proj_report = build_project_report(
                    report, import_nick, len(sch_files), cfg['dry_run'])

            except Exception as e:
                print(f'ERROR: {e}')
                import traceback
                traceback.print_exc()
            finally:
                self.log_capture.stop()
                self.after(0, self._on_step_done)

        import threading
        threading.Thread(target=run, daemon=True).start()

    # ---- Step 3: Finish ----

    def _build_step3(self):
        ctk.CTkLabel(self._content, text='Migration Complete',
                      font=ctk.CTkFont(size=18, weight='bold')).pack(
                          anchor='w', padx=10, pady=(10, 5))
        ctk.CTkLabel(self._content,
                      text='The migration has finished. Here is what to do next in KiCAD:\n\n'
                           '1. Open the KiCAD project\n'
                           '2. Run Tools \u2192 Update Symbols from Library (update all)\n'
                           '3. Save schematic, switch to PCB\n'
                           '4. Run Tools \u2192 Update PCB from Schematic\n'
                           '   - CHECK "Re-link footprints to schematic symbols"\n'
                           '   - UNCHECK "Replace footprints with those specified by symbols"',
                      justify='left', wraplength=700).pack(anchor='w', padx=10, pady=(0, 15))

        btn_frame = ctk.CTkFrame(self._content, fg_color='transparent')
        btn_frame.pack(fill='x', padx=10, pady=5)

        if hasattr(self, '_lib_report'):
            ctk.CTkButton(btn_frame, text='View Library Report',
                           command=lambda: self._show_report(
                               'Library Migration Report', self._lib_report)).pack(
                                   side='left', padx=(0, 10))

        if hasattr(self, '_proj_report'):
            ctk.CTkButton(btn_frame, text='View Project Report',
                           command=lambda: self._show_report(
                               'Project Remapping Report', self._proj_report)).pack(
                                   side='left')

    def _show_report(self, title, html):
        from ui.dialogs.report_dialog import show_report
        show_report(self, title, html)
