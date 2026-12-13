"""Windows single instance: kernel lifetime lock + event-driven window activation.

Imported before Qt and download dependencies. No lock files, network port or polling.
"""
import ctypes
from ctypes import wintypes
import os


class SingleInstance:
    def __init__(self, application='MusicWorkbench'):
        if os.name != 'nt': raise RuntimeError('单实例窗口唤醒目前仅支持 Windows')
        self.kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self.user = ctypes.WinDLL('user32', use_last_error=True)
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateMutexW.restype = wintypes.HANDLE
        self.kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateEventW.restype = wintypes.HANDLE
        for name in ('CloseHandle', 'SetEvent', 'ResetEvent'):
            getattr(self.kernel, name).argtypes = [wintypes.HANDLE]
            getattr(self.kernel, name).restype = wintypes.BOOL
        self.user.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
        self.user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        self.user.GetPropW.restype = wintypes.HANDLE
        self.user.RemovePropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
        self.user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
        self.user.SetForegroundWindow.argtypes = [wintypes.HWND]
        # Local namespace is session-scoped; the username separates Run As users.
        username = ctypes.create_unicode_buffer(256)
        length = wintypes.DWORD(len(username))
        ctypes.WinDLL('advapi32').GetUserNameW(username, ctypes.byref(length))
        self.name = 'Local\\' + application + '.v1.' + username.value
        self.marker = application + '.Window.v1.' + username.value
        self.window = self.notifier = None
        self.hwnd = None
        self.mutex = self.kernel.CreateMutexW(None, False, self.name)
        if not self.mutex: raise ctypes.WinError(ctypes.get_last_error())
        self.is_primary = ctypes.get_last_error() != 183
        self.event = self.kernel.CreateEventW(None, True, False, self.name + '.Activate')
        if not self.event:
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def notify_existing(self):
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, parameter):
            if self.user.GetPropW(hwnd, self.marker):
                pid = wintypes.DWORD()
                self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                self.user.AllowSetForegroundWindow(pid.value)
                return False
            return True
        self.user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        self.user.EnumWindows(callback_type(visit), 0)
        if not self.kernel.SetEvent(self.event): raise ctypes.WinError(ctypes.get_last_error())

    def attach(self, window):
        from PyQt5.QtCore import QWinEventNotifier
        if not self.is_primary: raise RuntimeError('只有主实例可创建窗口')
        self.window = window
        self.hwnd = int(window.winId())
        if not self.user.SetPropW(self.hwnd, self.marker, 1): raise ctypes.WinError(ctypes.get_last_error())
        self.notifier = QWinEventNotifier(self.event, window)
        self.notifier.activated.connect(self.activate)

    def activate(self, *_):
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QApplication
        self.kernel.ResetEvent(self.event)
        if not self.window: return
        # Preserve the maximized state when restoring from the taskbar.
        self.window.setWindowState(self.window.windowState() & ~Qt.WindowMinimized)
        self.window.show()
        target = QApplication.activeModalWidget() or self.window
        target.raise_()
        target.activateWindow()
        self.user.SetForegroundWindow(int(target.winId()))

    def close(self):
        if self.notifier:
            self.notifier.setEnabled(False)
            self.notifier.deleteLater()
            self.notifier = None
        if self.hwnd:
            self.user.RemovePropW(self.hwnd, self.marker)
            self.hwnd = None
        for name in ('event', 'mutex'):
            handle = getattr(self, name, None)
            if handle:
                self.kernel.CloseHandle(handle)
                setattr(self, name, None)

    def __enter__(self): return self
    def __exit__(self, *_): self.close()
