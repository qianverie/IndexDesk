"""Session shortcuts for opening IndexDesk from the desktop."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
from threading import Lock, Thread

from launcher_signal import LauncherSignal, kernel
from preferences import Preferences
from win_key import WindowsKeyHook
from catalog import DEFAULT_DATA

WM_HOTKEY = 0x0312
WM_TIMER = 0x0113
WIN_TAP = 0x8034
HOTKEY_ID = 1
FALLBACK_KEY = ord("I")
FALLBACK_MODIFIERS = 0x4003  # Ctrl, Alt, and no repeat
HELPER_EVENT = r"Local\IndexDesk.Hotkeys"


def summon(data,user,preload=False,toggle=False):
    signal = LauncherSignal(data,False)
    try:
        if signal.existing:
            if not preload:
                signal.activate(toggle)
            return
    finally:
        signal.close()
    child = subprocess.Popen([sys.executable,"-B",str(Path(__file__).with_name("main.py")),
                              "--data-dir",str(data),"--preload" if preload else "--launcher"],
                             creationflags=subprocess.CREATE_NO_WINDOW)
    if not preload:
        user.AllowSetForegroundWindow(child.pid)


def main(data=None):
    if data is None:
        data = (Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DATA).resolve()
    # Keep one owner per desktop session even when another app holds the fallback hotkey.
    ctypes.set_last_error(0)
    owner = kernel.CreateEventW(None, True, False, HELPER_EVENT)
    if not owner:
        return 1
    try:
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            return 0
        return run_hotkeys(data)
    finally:
        kernel.CloseHandle(owner)


def run_hotkeys(data):
    user = ctypes.WinDLL("user32",use_last_error=True)
    user.SetTimer.argtypes = [wintypes.HWND,ctypes.c_size_t,wintypes.UINT,ctypes.c_void_p]
    user.SetTimer.restype = ctypes.c_size_t
    user.KillTimer.argtypes = [wintypes.HWND,ctypes.c_size_t]
    user.PostThreadMessageW.argtypes = [wintypes.DWORD,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    user.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG),wintypes.HWND,wintypes.UINT,wintypes.UINT]
    user.GetMessageW.restype = ctypes.c_int
    thread_id = ctypes.windll.kernel32.GetCurrentThreadId()

    lock = Lock()
    def open_launcher(preload=False,toggle=False):
        with lock:
            summon(data,user,preload,toggle)

    prefs = Preferences(data)
    hook = WindowsKeyHook(lambda:user.PostThreadMessageW(thread_id,WIN_TAP,0,0))
    timer = user.SetTimer(None,0,750,None)
    fallback_registered = False
    applied = None
    try:
        if not timer:
            return 1
        fallback_registered = bool(user.RegisterHotKey(None,HOTKEY_ID,FALLBACK_MODIFIERS,FALLBACK_KEY))
        msg = wintypes.MSG()
        while user.GetMessageW(ctypes.byref(msg),None,0,0)>0:
            if msg.message==WM_TIMER and msg.wParam==timer:
                if not fallback_registered:
                    fallback_registered = bool(user.RegisterHotKey(None,HOTKEY_ID,FALLBACK_MODIFIERS,FALLBACK_KEY))
                enabled = prefs.read()["win_key_launcher"]
                if enabled != applied:
                    applied = hook.set_enabled(enabled)
                    if applied:
                        Thread(target=open_launcher,args=(True,),name="launcher-preload",daemon=True).start()
            elif (msg.message==WM_HOTKEY and msg.wParam==HOTKEY_ID and fallback_registered) or (msg.message==WIN_TAP and applied):
                Thread(target=open_launcher,kwargs={"toggle":True},
                       name="launcher-open",daemon=True).start()
    finally:
        hook.set_enabled(False)
        if timer:
            user.KillTimer(None,timer)
        if fallback_registered:
            user.UnregisterHotKey(None,HOTKEY_ID)
    return 0


if __name__=="__main__":
    sys.exit(main())
