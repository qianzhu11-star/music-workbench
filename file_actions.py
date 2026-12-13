"""Plan exact-copy removal, then move explicit files to Windows Recycle Bin."""
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
from PyQt5.QtCore import QThread, pyqtSignal
from local_library import AUDIO_EXTENSIONS


def under_root(path, root):
    try:
        path, root = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(root))
        return os.path.commonpath([path, root]) == root
    except ValueError: return False


def signature(path):
    stat = os.stat(path)
    return (stat.st_size, stat.st_mtime_ns, stat.st_ino)


def digest(path, cancelled):
    value = hashlib.sha256()
    with open(path, 'rb') as stream:
        while True:
            if cancelled(): raise InterruptedError('已取消删除检查')
            block = stream.read(1024 * 1024)
            if not block: break
            value.update(block)
    return value.digest()


def deletion_plan(path, library_directory, phone_directory, cancelled=lambda: False):
    path = str(Path(path).absolute())
    if not under_root(path, library_directory) or Path(path).suffix.lower() not in AUDIO_EXTENSIONS or not Path(path).is_file():
        raise ValueError('只能删除当前曲库中的音乐文件，请刷新曲库后重试')
    initial = signature(path)
    original_hash = digest(path, cancelled)
    if signature(path) != initial: raise ValueError('文件正在变化，请稍后重试')
    files = [{'path': path, 'signature': initial, 'kind': '曲库'}]
    seen = {os.path.normcase(os.path.realpath(path))}
    for root, directories, names in os.walk(phone_directory):
        if cancelled(): raise InterruptedError('已取消删除检查')
        directories[:] = [name for name in directories if not name.startswith('.') and name not in {'backups','build','dist','logs','lyrics-cache','_internal','__pycache__'}]
        for name in names:
            candidate = os.path.join(root, name)
            key = os.path.normcase(os.path.realpath(candidate))
            if key in seen or Path(name).suffix.lower() not in AUDIO_EXTENSIONS or not under_root(candidate, phone_directory): continue
            try:
                before = signature(candidate)
                if before[0] != initial[0]: continue
                if digest(candidate, cancelled) == original_hash and signature(candidate) == before:
                    files.append({'path': candidate, 'signature': before, 'kind': '手机副本'})
                    seen.add(key)
            except InterruptedError: raise
            except OSError: continue
    return files


class DeletePlanWorker(QThread):
    ready = pyqtSignal(list)
    failed = pyqtSignal(str)

    def __init__(self, path, library, phone, parent=None):
        super().__init__(parent)
        self.path, self.library, self.phone = path, library, phone

    def run(self):
        try:
            plan = deletion_plan(self.path, self.library, self.phone, self.isInterruptionRequested)
            if not self.isInterruptionRequested(): self.ready.emit(plan)
        except InterruptedError: pass
        except Exception as error:
            if not self.isInterruptionRequested(): self.failed.emit(str(error))


def recycle_plan(plan, library_directory, phone_directory, parent_hwnd=0):
    if os.name != 'nt': raise RuntimeError('回收站删除仅支持 Windows')
    paths = []
    for item in plan:
        path = item['path']
        root = library_directory if item['kind'] == '曲库' else phone_directory
        if not under_root(path, root) or Path(path).suffix.lower() not in AUDIO_EXTENSIONS:
            raise ValueError('文件位置已变化，已取消删除')
        if signature(path) != tuple(item['signature']): raise ValueError('文件自确认前已变化，已取消删除')
        paths.append(os.path.abspath(path))
    if not paths: return
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [('hwnd',wintypes.HWND),('wFunc',wintypes.UINT),('pFrom',wintypes.LPCWSTR),
                    ('pTo',wintypes.LPCWSTR),('fFlags',wintypes.WORD),('fAnyOperationsAborted',wintypes.BOOL),
                    ('hNameMappings',ctypes.c_void_p),('lpszProgressTitle',wintypes.LPCWSTR)]
    # FOF_ALLOWUNDO + FOF_WANTNUKEWARNING: never silently fall back to permanent deletion.
    operation = SHFILEOPSTRUCTW()
    operation.hwnd, operation.wFunc = parent_hwnd, 3  # FO_DELETE
    source = ctypes.create_unicode_buffer('\0'.join(paths) + '\0\0')
    operation.pFrom = ctypes.cast(source, wintypes.LPCWSTR)
    operation.fFlags = 0x40 | 0x4000 | 0x10 | 0x4  # recycle, warn if irreversible, confirm in our UI, quiet
    shell = ctypes.WinDLL('shell32')
    shell.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
    shell.SHFileOperationW.restype = ctypes.c_int
    code = shell.SHFileOperationW(ctypes.byref(operation))
    if code or operation.fAnyOperationsAborted:
        raise OSError(f'部分文件未能移到回收站（代码 {code}），文件可能正在使用；请刷新后检查')
