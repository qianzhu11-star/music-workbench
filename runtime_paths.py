"""Resolve all user folders from the project, never from the working directory."""
import os
import sys
from pathlib import Path

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
DEFAULT_LIBRARY_DIRS = ('music', 'phone')


def resolve_path(value):
    value = os.path.expandvars(os.path.expanduser(str(value)))
    return os.path.normpath(value if os.path.isabs(value) else os.path.join(APP_DIR, value))


def portable_path(value):
    try:
        return os.path.relpath(resolve_path(value), APP_DIR).replace('\\', '/')
    except ValueError:
        # Windows cannot represent a different drive as a relative path.
        return resolve_path(value)


def default_settings():
    return {'work_dir': 'phone', 'organized_dir': 'music', 'library_dirs': ['music', 'phone'],
            'dir_structure': 'flat', 'is_dark': False, 'ui_style': 'zen', 'cookies': {}, 'quark_cookies': '',
            'selected_sources': ['KuwoMusicClient', 'MiguMusicClient'], 'search_timeout': 12,
            'lyrics_online': True}


def portable_settings(settings):
    result = dict(settings)
    result.pop('foobar_path', None)
    for key in ('work_dir', 'organized_dir', 'last_track'):
        if result.get(key): result[key] = portable_path(result[key])
    if 'library_dirs' in result:
        result['library_dirs'] = [portable_path(path) for path in result['library_dirs']]
    return result
