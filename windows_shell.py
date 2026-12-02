"""Windows Shell operations on paths resolved by the desktop bridge."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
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


def receipt_path(item):
    # IShellItem::GetDisplayName(SIGDN_FILESYSPATH)
    value = P()
    check(method(item, 5, UINT, P)(item, 0x80058000, C.byref(value)))
    try:
        if not value:
            raise ValueError("Windows 回执缺少文件系统位置")
        return Path(C.wstring_at(value))
    finally:
        C.windll.ole32.CoTaskMemFree(value)


def valid_bin_path(path, source):
    return (path.drive.casefold() == source.drive.casefold() and len(path.parts) == 4
            and path.is_absolute() and path.parts[1].casefold() == "$recycle.bin"
            and path.parts[2].upper().startswith("S-1-") and path.name.upper().startswith("$R"))


def recycle(path, *, verify=None, verify_result=None, record_receipt=None):
    from cleanup import identity, locked_directories, metadata_handle, verify_location, win32_path
    path = Path(path)
    shell=C.WinDLL("shell32")
    iid_item=guid("43826D1E-E718-42EE-BC55-A1E261C37BFE")
    directory = path.is_dir()
    with apartment(), locked_directories(path.parent):
        parent,item,bin_folder,transfer,dest=(P() for _ in range(5))
        try:
            for name,out in ((win32_path(path.parent),parent),(win32_path(path),item),
                             ("shell:RecycleBinFolder",bin_folder)):
                check(shell.SHCreateItemFromParsingName(name,None,iid_item,C.byref(out)))
            check(method(parent,3,P,P,P,P)(parent,None,guid("D5E346A1-F753-4932-B403-4574800E2498"),
                     guid("00ADB003-BDE9-45C6-8E29-D09F9353E108"),C.byref(transfer)))
            with metadata_handle(path,directory=directory) as source_handle:
                expected = identity(source_handle,directory=directory)[0]
                if verify is not None:
                    verify()
                verify_location(source_handle,path)
                result=method(transfer,8,P,P,UINT,P)(transfer,item,bin_folder,0x80,C.byref(dest))
                target = receipt_path(dest) if dest else None
                if target and not valid_bin_path(target,path):
                    raise ValueError("回执位置不在同卷回收站")
                if target and record_receipt:
                    record_receipt(target)
                check(result)
                if result not in (0,0x270008) or not target:
                    raise OSError("Windows 未确认项目已移入回收站。")
                with locked_directories(target.parent), metadata_handle(target,directory=directory,reserve_name=True) as handle:
                    verify_location(source_handle,target)
                    actual = identity(handle,directory=directory)[0]
                    if actual[0] != expected[0] or (not directory and actual != expected):
                        raise ValueError("回收站回执的对象身份不符")
                    if verify_result:
                        verify_result(target)
        finally:
            for obj in (dest,transfer,bin_folder,item,parent):
                release(obj)


def readonly_menu():
    """Return only commands owned by IndexDesk. No Shell extensions are loaded."""
    user = C.WinDLL("user32", use_last_error=True)
    user.CreateWindowExW.restype = P
    user.CreatePopupMenu.restype = P
    hwnd = P(user.CreateWindowExW(0,"STATIC","IndexDesk Shell",0x80000000,0,0,0,0,None,None,None,None))
    popup = P(user.CreatePopupMenu())
    try:
        if not hwnd or not popup:
            raise C.WinError(C.get_last_error())
        for command, label in ((1,"定位"), (2,"复制路径")):
            if not user.AppendMenuW(popup,0,command,label):
                raise C.WinError(C.get_last_error())
        point = W.POINT()
        user.GetCursorPos(C.byref(point))
        user.SetForegroundWindow(hwnd)
        command = user.TrackPopupMenuEx(popup,0x102,point.x,point.y,hwnd,None)
        return {1:"locate", 2:"copy"}.get(command)
    finally:
        if popup: user.DestroyMenu(popup)
        if hwnd: user.DestroyWindow(hwnd)
