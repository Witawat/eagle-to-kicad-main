import customtkinter as ctk

from ui.config import load as load_config, save as save_config
from ui.tabs.library_tab import LibraryTab
from ui.tabs.project_tab import ProjectTab
from ui.dialogs.wizard import WizardDialog


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = load_config()

        self.title('EAGLE to KiCad Migration Tools')
        size = self.cfg.get('window_size', (1200, 800))
        self.geometry(f'{size[0]}x{size[1]}')
        self.minsize(900, 600)

        pos = self.cfg.get('window_pos')
        if pos:
            self.geometry(f'+{pos[0]}+{pos[1]}')

        ctk.set_appearance_mode(self.cfg.get('appearance_mode', 'system'))

        self._build_ui()

        self.protocol('WM_DELETE_WINDOW', self._on_close)

    def _build_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # Toolbar
        toolbar = ctk.CTkFrame(self, height=40)
        toolbar.grid(row=0, column=0, sticky='ew', padx=5, pady=(5, 0))
        toolbar.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(toolbar, text='EAGLE to KiCad',
                      font=ctk.CTkFont(size=16, weight='bold')).pack(
                          side='left', padx=10)

        ctk.CTkButton(toolbar, text='\u2728 Wizard',
                       font=ctk.CTkFont(weight='bold'),
                       command=self._open_wizard,
                       fg_color='#1a73e8', hover_color='#1557b0',
                       height=30, width=100).pack(side='right', padx=5)

        self._theme_btn = ctk.CTkButton(
            toolbar, text='\u263d System', width=90, height=30,
            command=self._toggle_theme)
        self._theme_btn.pack(side='right', padx=5)

        # Tabs
        self._tabview = ctk.CTkTabview(self)
        self._tabview.grid(row=1, column=0, sticky='nsew', padx=5, pady=5)

        tab_lib = self._tabview.add('Library Migration')
        tab_proj = self._tabview.add('Project Remapping')

        self.library_tab = LibraryTab(tab_lib)
        self.library_tab.pack(fill='both', expand=True)

        self.project_tab = ProjectTab(tab_proj)
        self.project_tab.pack(fill='both', expand=True)

        # Status bar
        status_bar = ctk.CTkFrame(self, height=25)
        status_bar.grid(row=2, column=0, sticky='ew', padx=5, pady=(0, 5))
        self._status_label = ctk.CTkLabel(
            status_bar, text='Ready',
            font=ctk.CTkFont(size=11), text_color='gray')
        self._status_label.pack(side='left', padx=10)

    def _open_wizard(self):
        WizardDialog(self)

    def _toggle_theme(self):
        modes = ['system', 'light', 'dark']
        current = ctk.get_appearance_mode().lower()
        try:
            idx = modes.index(current)
        except ValueError:
            idx = 0
        next_mode = modes[(idx + 1) % len(modes)]
        ctk.set_appearance_mode(next_mode)
        self._theme_btn.configure(
            text={'\u263d System': '\u2600 Light', '\u2600 Light': '\u263e Dark',
                   '\u263e Dark': '\u263d System'}.get(
                       self._theme_btn.cget('text'), '\u263d System'))

    def _on_close(self):
        # Save settings from both tabs
        try:
            self.library_tab.save_settings()
        except Exception:
            pass
        try:
            self.project_tab.save_settings()
        except Exception:
            pass

        self.cfg['window_size'] = (self.winfo_width(), self.winfo_height())
        try:
            self.cfg['window_pos'] = (self.winfo_x(), self.winfo_y())
        except Exception:
            pass
        self.cfg['appearance_mode'] = ctk.get_appearance_mode()
        save_config(self.cfg)
        self.destroy()
