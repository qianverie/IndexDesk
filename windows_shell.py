"""Windows Shell operations on paths resolved by the desktop bridge."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
import os
from pathlib import Path
from uuid import UUID

P = C.c_void_p
UINT = C.c_uint
HRESULT = C.c_long


def guid(value):
    return C.create_string_buffer(UUID(value).bytes_le)


def check(result):
    if result < 0:
        raise OSError(f"Windows Shell 操作失败 (0x{result & 0xffffffff:08X})")
    return result


def method(obj, index, *args, result=HRESULT):
    table = C.cast(obj, C.POINTER(C.POINTER(P))).contents
    return C.WINFUNCTYPE(result, P, *args)(table[index])


def release(obj):
    if obj: method(obj, 2, result=UINT)(obj)


@contextmanager
def apartment():
    ole = C.windll.ole32
    check(ole.CoInitializeEx(None, 2))
    try: yield ole
    finally: ole.CoUninitialize()


def recycle(path, *, verify=None):
    from cleanup import win32_path
    path=Path(path)
    shell=C.WinDLL("shell32")
    iid_item=guid("43826D1E-E718-42EE-BC55-A1E261C37BFE")
    # ITransferSource::RecycleItem targets the Shell bin explicitly.
    # The operation exposes no permanent deletion or confirmation fallback.
    with apartment():
        parent,item,bin_folder,transfer,dest=(P() for _ in range(5))
        try:
            for name,out in ((win32_path(path.parent),parent),(win32_path(path),item),
                             ("shell:RecycleBinFolder",bin_folder)):
                check(shell.SHCreateItemFromParsingName(name,None,iid_item,C.byref(out)))
            # IShellItem::BindToHandler(BHID_Transfer, IID_ITransferSource)
            check(method(parent,3,P,P,P,P)(parent,None,guid("D5E346A1-F753-4932-B403-4574800E2498"),
                     guid("00ADB003-BDE9-45C6-8E29-D09F9353E108"),C.byref(transfer)))
            if verify is not None:
                verify()
            result=check(method(transfer,8,P,P,UINT,P)(transfer,item,bin_folder,0x80,C.byref(dest)))
            if result not in (0,0x270008) or not dest or os.path.lexists(win32_path(path)):
                raise OSError("Windows 未确认项目已移入回收站。")
        finally:
            for obj in (dest,transfer,bin_folder,item,parent):
                release(obj)


class Invoke(C.Structure):
    _fields_=[("cbSize",UINT),("mask",UINT),("hwnd",P),("verb",P),("parameters",P),
              ("directory",P),("show",C.c_int),("hotkey",UINT),("icon",P)]


def context_menu(path):
    user=C.windll.user32
    shell=C.windll.shell32
    with apartment() as ole:
        pidl,folder,child,menu,extended=P(),P(),P(),P(),P()
        hwnd=popup=None
        try:
            check(shell.SHParseDisplayName(str(path),None,C.byref(pidl),0,None))
            check(shell.SHBindToParent(pidl,guid("000214E6-0000-0000-C000-000000000046"),
                                       C.byref(folder),C.byref(child)))
            user.CreateWindowExW.restype=P
            hwnd=P(user.CreateWindowExW(0,"STATIC","IndexDesk Shell",0x80000000,0,0,0,0,None,None,None,None))
            if not hwnd: raise C.WinError()
            check(method(folder,10,P,UINT,P,P,P,P)(folder,hwnd,1,C.byref(child),
                  guid("000214E4-0000-0000-C000-000000000046"),None,C.byref(menu)))
            user.CreatePopupMenu.restype=P
            popup=P(user.CreatePopupMenu())
            check(method(menu,3,P,UINT,UINT,UINT,UINT)(menu,popup,0,1,0x7fff,0x100))
            proc_type=C.WINFUNCTYPE(C.c_ssize_t,P,UINT,C.c_size_t,C.c_ssize_t)
            user.SetWindowLongPtrW.restype=P
            user.CallWindowProcW.argtypes=[P,P,UINT,C.c_size_t,C.c_ssize_t]
            user.CallWindowProcW.restype=C.c_ssize_t
            old=None
            if method(menu,0,P,P)(menu,guid("BCFCE0A0-EC17-11D0-8D10-00A0C90F2719"),C.byref(extended))>=0:
                @proc_type
                def handler(window,msg,wp,lp):
                    if msg in (0x117,0x2b,0x2c,0x120):
                        result=C.c_ssize_t()
                        if method(extended,7,UINT,C.c_size_t,C.c_ssize_t,P)(extended,msg,wp,lp,C.byref(result))==0:
                            return result.value
                    return user.CallWindowProcW(old,window,msg,wp,lp)
                old=user.SetWindowLongPtrW(hwnd,-4,C.cast(handler,P))
            pt=W.POINT()
            user.GetCursorPos(C.byref(pt))
            user.SetForegroundWindow(hwnd)
            try: command=user.TrackPopupMenuEx(popup,0x102,pt.x,pt.y,hwnd,None)
            finally:
                if old: user.SetWindowLongPtrW(hwnd,-4,P(old))
            if command:
                invoke=Invoke(C.sizeof(Invoke),0,hwnd,command-1,None,None,1,0,None)
                check(method(menu,4,P)(menu,C.byref(invoke)))
        finally:
            if popup: user.DestroyMenu(popup)
            if hwnd: user.DestroyWindow(hwnd)
            release(extended);release(menu);release(folder)
            if pidl: ole.CoTaskMemFree(pidl)
