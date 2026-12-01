"""Windows Shell operations on paths resolved by the desktop bridge."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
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


def recycle(path):
    from cleanup import win32_path
    # The Shell progress sink vetoes delete notifications without the recycle flag.
    with apartment() as ole:
        op, item = P(), P()
        callbacks = []
        status = {"recycled": False}
        def callback(arguments, fn):
            callback_type = C.WINFUNCTYPE(HRESULT, P, *arguments)
            callbacks.append(callback_type(fn))
        callback([P,P], lambda self,iid,out: _query_sink(self,iid,out))
        callback([], lambda self: 2)
        callback([], lambda self: 1)
        callback([], lambda self: 0)
        callback([HRESULT], lambda self,hr: 0)
        for args in ([UINT,P,P],[UINT,P,P,HRESULT,P],[UINT,P,P,P],[UINT,P,P,P,HRESULT,P],
                     [UINT,P,P,P],[UINT,P,P,P,HRESULT,P]):
            callback(args,lambda *unused: 0)
        callback([UINT,P],lambda self,flags,src: 0 if flags & 0x80 else -2147467260)
        def finished(self, flags, src, hr, dest):
            status["recycled"]=hr>=0 and bool(dest)
            return 0
        callback([UINT,P,HRESULT,P],finished)
        for args in ([UINT,P,P],[UINT,P,P,P,UINT,HRESULT,P],[UINT,UINT],[],[],[]):
            callback(args,lambda *unused: 0)
        table=(P*len(callbacks))(*(C.cast(fn,P) for fn in callbacks))
        sink=C.pointer(C.cast(table,P))
        try:
            check(ole.CoCreateInstance(guid("3AD05575-8857-4850-9277-11B85BDB8E09"),None,1,
                  guid("947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8"),C.byref(op)))
            check(C.WinDLL("shell32").SHCreateItemFromParsingName(win32_path(path),None,
                  guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"),C.byref(item)))
            check(method(op,5,UINT)(op,0x80000|0x40|0x400|0x10|0x4))
            check(method(op,18,P,P)(op,item,sink))
            check(method(op,21)(op))
            aborted=W.BOOL()
            check(method(op,22,P)(op,C.byref(aborted)))
            if aborted or not status["recycled"]: raise OSError("Windows 未确认文件已移入回收站。")
        finally:
            release(item); release(op)


def _query_sink(self,iid,out):
    if C.string_at(iid,16) not in (UUID("00000000-0000-0000-C000-000000000046").bytes_le,
                                   UUID("04B0F1A7-9490-44BC-96E1-4296A31252E2").bytes_le):
        C.cast(out,C.POINTER(P))[0]=None
        return -2147467262
    C.cast(out,C.POINTER(P))[0]=self
    return 0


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
