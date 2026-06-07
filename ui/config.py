import json
import os
from pathlib import Path

CONFIG_DIR = Path.home() / '.eagle-to-kicad'
CONFIG_FILE = CONFIG_DIR / 'config.json'

DEFAULT_CONFIG = {
    'window_size': (1200, 800),
    'window_pos': None,
    'appearance_mode': 'system',
    'last_sch_dir': '',
    'last_lib_dir': '',
    'last_eagle_sch': '',
    'last_symbol_map': '',
    'last_fp_lib_table': '',
    'last_sym_lib_table': '',
    'last_import_lib': '',
    'last_report_dir': '',
    'recent_files': [],
}


def load() -> dict:
    if CONFIG_FILE.is_file():
        try:
            data = json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
            for k, v in DEFAULT_CONFIG.items():
                data.setdefault(k, v)
            return data
        except (json.JSONDecodeError, OSError):
            pass
    return dict(DEFAULT_CONFIG)


def save(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding='utf-8')
