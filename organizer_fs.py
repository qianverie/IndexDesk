"""No-overwrite moves and content verification for the Windows organizer."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from cleanup import BAD_ATTR, SKIP_ATTR, identity, metadata_handle, rename_object, win32_path

kernel = ct.WinDLL("kernel32", use_last_error=True)
kernel.CopyFileW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.BOOL]
INVALID = wt.HANDLE(-1).value


def physical(path):
    return Path(win32_path(path))


def safe_directory(path):
    """Check existing ancestors without traversing junctions or cloud placeholders."""
    for parent in [*reversed(path.parents), path]:
        try:
            info = physical(parent).lstat()
        except FileNotFoundError:
            continue
        if not physical(parent).is_dir() or info.st_file_attributes & BAD_ATTR:
            raise ValueError(f"目录含链接、云端占位或已被替换：{parent}")


def stamp(path, checked_dir=False):
    if not checked_dir:safe_directory(path.parent)
    real=physical(path)
    info = real.lstat()
    if not real.is_file() or info.st_nlink != 1 or info.st_file_attributes & (SKIP_ATTR | 2):
        raise ValueError("链接、隐藏、只读或特殊文件已受保护")
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def long_name(path):
    return "\\\\?\\" + str(path)


class StreamInfo(ct.Structure):
    _fields_ = [("size", ct.c_longlong), ("name", wt.WCHAR * 296)]


kernel.FindFirstStreamW.argtypes = [wt.LPCWSTR, ct.c_int, ct.POINTER(StreamInfo), wt.DWORD]
kernel.FindFirstStreamW.restype = wt.HANDLE
kernel.FindNextStreamW.argtypes = [wt.HANDLE, ct.POINTER(StreamInfo)]
kernel.FindClose.argtypes = [wt.HANDLE]


def streams(path):
    entry = StreamInfo()
    handle = kernel.FindFirstStreamW(long_name(path), 0, ct.byref(entry), 0)
    if handle == INVALID:
        error = ct.get_last_error()
        if error in (1, 38, 50):  # Filesystem without named data streams, or empty file.
            return [""]
        raise ct.WinError(error)
    names = [""]
    try:
        while True:
            if entry.name != "::$DATA":
                names.append(entry.name.removesuffix(":$DATA"))
            if not kernel.FindNextStreamW(handle, ct.byref(entry)):
                if ct.get_last_error() != 38:
                    raise ct.WinError(ct.get_last_error())
                break
    finally:
        kernel.FindClose(handle)
    return sorted(names)


def full_digest(path):
    before = stamp(path)
    parts = []
    for name in streams(path):
        with open(long_name(path) + name, "rb") as stream:
            parts.append([name, hashlib.file_digest(stream, "sha256").hexdigest()])
    if stamp(path) != before:
        raise ValueError("校验期间文件已变化")
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()


def sample(path):
    with physical(path).open("rb") as stream:
        start = stream.read(65536)
        stream.seek(max(0, os.fstat(stream.fileno()).st_size-65536))
        return hashlib.sha256(start + stream.read(65536)).digest()


def locked_rename(path, target, expected):
    safe_directory(target.parent)
    if stamp(path) != expected:
        raise ValueError("文件已被替换或编辑")
    with metadata_handle(path, exclusive=True) as handle:
        native, _ = identity(handle)
        # FILE_ID_INFO contains the volume serial and the little-endian file ID.
        ident = bytes.fromhex(native[0])
        write_ns = (int.from_bytes(bytes.fromhex(native[1]), "little") - 116444736000000000) * 100
        if int.from_bytes(ident[8:], "little") != expected[1] or native[2] != expected[2] or write_ns != expected[3]:
            raise ValueError("打开文件期间内容或身份发生变化")
        rename_object(handle, target)


def copy_verified(src, temporary, expected, digest):
    if not kernel.CopyFileW(long_name(src), long_name(temporary), True):
        raise ct.WinError(ct.get_last_error())
    with open(long_name(temporary), "r+b") as copied:
        os.fsync(copied.fileno())
    if full_digest(temporary) != digest or stamp(src) != expected or full_digest(src) != digest:
        raise ValueError("完整内容或附加数据流校验失败，原文件已保留")
    return stamp(temporary)


class RecycleItemMissing(ValueError):
    pass


def restore_bin(staged):
    # A random staging name identifies only this operation in the per-user Shell namespace.
    # Undelete through Shell also removes the corresponding Recycle Bin metadata.
    command = """
$ErrorActionPreference='Stop'
$folder=(New-Object -ComObject Shell.Application).Namespace(10)
$matches=@($folder.Items() | Where-Object {
    $_.ExtendedProperty('System.FileName') -eq $env:INDEXDESK_RESTORE_NAME -and
    $_.ExtendedProperty('System.Recycle.DeletedFrom') -eq $env:INDEXDESK_RESTORE_DIR
})
if ($matches.Count -ne 1) { exit 3 }
$matches[0].InvokeVerb('undelete')
"""
    result = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",command],
                            env={**os.environ, "INDEXDESK_RESTORE_NAME":staged.name,
                                 "INDEXDESK_RESTORE_DIR":str(staged.parent)},
                            creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, timeout=45)
    if result.returncode==3:
        raise RecycleItemMissing("回收站中找不到本批原件，文件可能已被清空或手动还原")
    if result.returncode:
        raise ValueError("Windows 暂时无法读取回收站，此项可重试")
    for _ in range(50):
        if physical(staged).exists():
            return
        time.sleep(.1)
    raise ValueError("Windows 未完成还原，请查看系统回收站")
