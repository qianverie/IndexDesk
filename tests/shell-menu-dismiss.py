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
labels=[]
user.SendMessageW.restype=W.LPARAM
user.GetMenuItemCount.argtypes=[W.HMENU]
user.GetMenuStringW.argtypes=[W.HMENU,W.UINT,W.LPWSTR,C.c_int,W.UINT]
@callback
def inspect(hwnd,_):
    global seen
    process=W.DWORD()
    user.GetWindowThreadProcessId(hwnd,C.byref(process))
    if process.value!=pid.value: return True
    name=C.create_unicode_buffer(120)
    user.GetClassNameW(hwnd,name,len(name))
    if name.value=="#32768":
        menu=user.SendMessageW(hwnd,0x1E1,0,0)  # MN_GETHMENU
        labels.clear()
        for position in range(user.GetMenuItemCount(menu)):
            text=C.create_unicode_buffer(200)
            user.GetMenuStringW(menu,position,text,len(text),0x400)
            labels.append(text.value)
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

if labels!=["定位","复制路径"]:raise RuntimeError(f"Unexpected native menu items {labels!r}")
