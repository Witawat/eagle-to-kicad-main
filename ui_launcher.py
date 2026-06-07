#!/usr/bin/env python3
"""
EAGLE to KiCad Migration Tools — Desktop UI

Launches a CustomTkinter GUI that wraps both eagle_kicad_library.py
and eagle_kicad_project.py into a single integrated tool.

Usage:
    python ui_launcher.py
"""

import sys
import os

# Ensure the project root is on sys.path so ui/ can import
# eagle_kicad_library and eagle_kicad_project.
_project_root = os.path.dirname(os.path.abspath(__file__))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from ui.app import App


def main():
    app = App()
    app.mainloop()


if __name__ == '__main__':
    main()
