"""Bring the existing launcher for a data directory forward, including from a shell hotkey."""
import ctypes
import hashlib
import os
from ctypes import wintypes
from time import monotonic, sleep

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
user = ctypes.windll.user32
kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel.CreateEventW.restype = wintypes.HANDLE
kernel.SetEvent.argtypes = kernel.CloseHandle.argtypes = [wintypes.HANDLE]
kernel.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD,ctypes.POINTER(wintypes.HANDLE),wintypes.BOOL,wintypes.DWORD,
]
kernel.WaitForMultipleObjects.restype = wintypes.DWORD
user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
user.GetPropW.restype = wintypes.HANDLE
user.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
user.GetForegroundWindow.restype = wintypes.HWND
user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
user.GetWindowThreadProcessId.restype = wintypes.DWORD
user.SetForegroundWindow.argtypes = user.IsIconic.argtypes = user.IsWindowVisible.argtypes = [wintypes.HWND]
user.ShowWindow.argtypes = [wintypes.HWND,ctypes.c_int]
user.GetWindowLongW.argtypes = [wintypes.HWND,ctypes.c_int]
user.SetWindowLongW.argtypes = [wintypes.HWND,ctypes.c_int,wintypes.LONG]
user.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
OPEN_LAUNCHER, TOGGLE_LAUNCHER, OPEN_ORGANIZER = range(3)


def foreground(hwnd):
    if user.IsIconic(hwnd):
        user.ShowWindow(hwnd, 9)
    if user.GetForegroundWindow() == hwnd or user.SetForegroundWindow(hwnd):
        return
    current = kernel.GetCurrentThreadId()
    active = user.GetWindowThreadProcessId(user.GetForegroundWindow(), None)
    attached = active and current != active and user.AttachThreadInput(current, active, True)
    try:
        user.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user.AttachThreadInput(current, active, False)


class LauncherSignal:
    def __init__(self, data, requested):
        digest = hashlib.sha256(os.path.normcase(str(data)).encode()).hexdigest()[:24]
        self.name = "IndexDesk.Launcher." + digest
        self.event = kernel.CreateEventW(None, False, requested, "Local\\" + self.name)
        if not self.event:
            raise ctypes.WinError(ctypes.get_last_error())
        self.existing = ctypes.get_last_error() == 183
        self.toggle_event = kernel.CreateEventW(None,False,False,"Local\\"+self.name+".Toggle")
        if not self.toggle_event:
            error = ctypes.get_last_error()
            kernel.CloseHandle(self.event)
            raise ctypes.WinError(error)
        self.organizer_event = kernel.CreateEventW(None,False,False,"Local\\"+self.name+".Organizer")
        if not self.organizer_event:
            error = ctypes.get_last_error()
            kernel.CloseHandle(self.toggle_event)
            kernel.CloseHandle(self.event)
            raise ctypes.WinError(error)

    def activate(self,toggle=False,*,organizer=False):
        @ENUM
        def find(hwnd, _):
            if not user.GetPropW(hwnd, self.name):
                return True
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            if pid.value:
                user.AllowSetForegroundWindow(pid.value)
            return False
        user.EnumWindows(find, 0)
        event = self.toggle_event if toggle else self.event
        kernel.SetEvent(self.organizer_event if organizer else event)

    def watch(self, window, initial_launcher=False):
        window.events.loaded.wait()
        hwnd = window.native.Handle.ToInt64()
        user.SetPropW(hwnd, self.name, 1)
        if initial_launcher:
            foreground(hwnd)
        events = (wintypes.HANDLE * 3)(self.event,self.toggle_event,self.organizer_event)
        while not window.events.closed.is_set():
            request = kernel.WaitForMultipleObjects(len(events),events,False,0xffffffff)
            if request not in (OPEN_LAUNCHER, TOGGLE_LAUNCHER, OPEN_ORGANIZER) or window.events.closed.is_set():
                return
            if (request==TOGGLE_LAUNCHER and user.IsWindowVisible(hwnd) and user.GetForegroundWindow()==hwnd and not user.IsIconic(hwnd)
                and window.evaluate_js("Boolean(window.themeHost?.summoned && !document.querySelector('dialog[open] [data-cleanup-busy], #alternate-theme > [data-cleanup-busy]'))")):
                window.evaluate_js("window.themeHost.summoned=false")
                window.minimize()
                continue
            deadline = monotonic()+4
            # The organizer can queue its route during theme initialization.
            ready = request==OPEN_ORGANIZER or window.evaluate_js("Boolean(window.themeHost?.core.state.result)")
            while not ready and monotonic()<deadline and not window.events.closed.is_set():
                sleep(.05)
                ready = window.evaluate_js("Boolean(window.themeHost?.core.state.result)")
            if window.events.closed.is_set():
                return
            if not window.focus:
                window.focus = True
                style = user.GetWindowLongW(hwnd,GWL_EXSTYLE)
                user.SetWindowLongW(hwnd,GWL_EXSTYLE,style & ~WS_EX_NOACTIVATE)
            if not user.IsWindowVisible(hwnd):
                window.show()
            foreground(hwnd)
            if ready:
                window.evaluate_js("window.themeHost.openOrganizer()" if request==OPEN_ORGANIZER else "window.themeHost.summonLauncher()")

    def close(self):
        kernel.CloseHandle(self.event)
        kernel.CloseHandle(self.toggle_event)
        kernel.CloseHandle(self.organizer_event)
