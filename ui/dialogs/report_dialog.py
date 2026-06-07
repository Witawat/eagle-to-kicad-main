import os
import tempfile
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk


def show_report(master, title, html_content):
    dialog = ctk.CTkToplevel(master)
    dialog.title(title)
    dialog.geometry('750x550')
    dialog.minsize(600, 400)
    dialog.transient(master)
    dialog.grab_set()

    dialog.grid_columnconfigure(0, weight=1)
    dialog.grid_rowconfigure(1, weight=1)

    # Header
    hdr = ctk.CTkFrame(dialog)
    hdr.grid(row=0, column=0, sticky='ew', padx=10, pady=(10, 0))
    hdr.grid_columnconfigure(1, weight=1)

    ctk.CTkLabel(hdr, text=title,
                  font=ctk.CTkFont(size=15, weight='bold')).grid(
                      row=0, column=0, padx=5, sticky='w')

    ctk.CTkButton(hdr, text='Copy to Clipboard', width=130,
                   command=lambda: _copy(html_content)).grid(
                       row=0, column=1, padx=5, sticky='e')
    ctk.CTkButton(hdr, text='Save as HTML...', width=120,
                   command=lambda: _save(html_content)).grid(
                       row=0, column=2, padx=5, sticky='e')
    ctk.CTkButton(hdr, text='Close', width=80,
                   command=dialog.destroy).grid(
                       row=0, column=3, padx=5, sticky='e')

    # Content
    textbox = ctk.CTkTextbox(dialog, wrap='word')
    textbox.grid(row=1, column=0, sticky='nsew', padx=10, pady=10)

    # Strip HTML tags for display
    import re
    plain = re.sub(r'<[^>]+>', '', html_content)
    plain = re.sub(r'\n{3,}', '\n\n', plain)
    textbox.insert('1.0', plain)
    textbox.configure(state='disabled')

    def _copy(html):
        dialog.clipboard_clear()
        dialog.clipboard_append(html)
        messagebox.showinfo('Copied', 'HTML report copied to clipboard.')

    def _save(html):
        path = filedialog.asksaveasfilename(
            title='Save Report As',
            defaultextension='.html',
            filetypes=[('HTML', '*.html'), ('All Files', '*.*')])
        if path:
            Path(path).write_text(html, encoding='utf-8')
            messagebox.showinfo('Saved', f'Report saved to {path}')
