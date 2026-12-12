"""Build a self-contained Windows folder without collecting personal runtime data."""
import os
import subprocess
import sys
from pathlib import Path


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed',
               '--name', 'MusicWorkbench', '--distpath', str(root / 'dist'),
               '--workpath', str(root / 'build'), '--specpath', str(root / 'build'),
               '--collect-all', 'musicdl', '--collect-data', 'fake_useragent',
               '--collect-data', 'pywidevine', '--collect-data', 'curl_cffi',
               '--hidden-import', 'PyQt5.QtMultimedia', '--hidden-import', 'PyQt5.QtTest',
               '--exclude-module', 'PySide6', '--exclude-module', 'PyQt6',
               '--add-data', str(root / 'LICENSE') + os.pathsep + '.',
               str(root / 'launch_music.py')]
    subprocess.run(command, cwd=root, check=True)
    print('Built: ' + str(root / 'dist' / 'MusicWorkbench' / 'MusicWorkbench.exe'))
