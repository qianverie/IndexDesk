"""Dismiss just the test window's Shell menu on the private desktop."""
import ctypes as C
from ctypes import wintypes as W
import os
import sys
import time

user=C.WinDLL("user32",use_last_error=True)
desktop_name=os.environ["INDEXDESK_TEST_DESKTOP"]
if not desktop_name.startswith("IndexDeskFirstRun-"):
    raise RuntimeError("A private IndexDesk test desktop is required")
user.OpenDesktopW.argtypes=[W.LPCWSTR,W.DWORD,W.BOOL,W.DWORD]
user.OpenDesktopW.restype=W.HANDLE
desktop=W.HANDLE(user.OpenDesktopW(desktop_name,0,False,0x1ff))
if not desktop or not user.SetThreadDesktop(desktop):raise C.WinError(C.get_last_error())
pid=W.DWORD()
tid=user.GetWindowThreadProcessId(W.HWND(int(sys.argv[1])),C.byref(pid))
if not tid: raise C.WinError(C.get_last_error())
callback=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
seen=False
@callback
def inspect(hwnd,_):
    global seen
    process=W.DWORD()
    user.GetWindowThreadProcessId(hwnd,C.byref(process))
    if process.value!=pid.value: return True
    name=C.create_unicode_buffer(120)
    user.GetClassNameW(hwnd,name,len(name))
    if name.value=="#32768":
        seen=True
        user.PostMessageW(hwnd,0x100,27,0)
    if seen and name.value.lower()=="static":
        user.GetWindowTextW(hwnd,name,len(name))
        if name.value=="IndexDesk Shell":user.PostMessageW(hwnd,0x1f,0,0)
    return True

deadline=time.monotonic()+7
while not seen and time.monotonic()<deadline:
    user.EnumDesktopWindows(desktop,inspect,0)
    time.sleep(.04)
if not seen:raise RuntimeError("Native Shell menu did not open on the fixture desktop")
