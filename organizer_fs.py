"""No-overwrite moves and content verification for the Windows organizer."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from cleanup import BAD_ATTR, SKIP_ATTR, identity, metadata_handle, rename_object, win32_path
from organizer_win32 import (READ_CONTROL, install_dacl, locked_directories, private_output, require_dacl_volume,
                             security, verify_copy_dacl)

kernel = ct.WinDLL("kernel32", use_last_error=True)
INVALID = wt.HANDLE(-1).value


def physical(path):
    return Path(win32_path(path))


def same_volume(src,dest):
    return physical(src).stat().st_dev==physical(dest).stat().st_dev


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
    if not real.is_file() or info.st_nlink != 1 or info.st_file_attributes & (SKIP_ATTR | 2) or not info.st_ino:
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


def locked_rename(path, target, expected, *, copy_dacl=None):
    with locked_directories(path.parent,target.parent):
        if stamp(path,checked_dir=True) != expected:
            raise ValueError("文件已被替换或编辑")
        with metadata_handle(path, exclusive=True, add_member=READ_CONTROL if copy_dacl else 0) as handle:
            verify_stamp(handle,expected)
            if copy_dacl:
                verify_copy_dacl(handle, copy_dacl)
            rename_object(handle, target)


def verify_stamp(handle, expected):
    native, _ = identity(handle)
    ident = bytes.fromhex(native[0])
    write_ns = (int.from_bytes(bytes.fromhex(native[1]), "little") - 116444736000000000) * 100
    if int.from_bytes(ident[8:],"little")!=expected[1] or native[2]!=expected[2] or write_ns!=expected[3]:
        raise ValueError("打开文件期间内容或身份发生变化")


def copy_verified(src, temporary, expected, digest, record_identity, expected_dacl):
    with (locked_directories(src.parent,temporary.parent),
          metadata_handle(src,reserve_name=True,add_member=READ_CONTROL | 1) as source,
          metadata_handle(temporary.parent,directory=True) as directory,
          security(source) as (acl, source_dacl, _)):
        require_dacl_volume(source)
        require_dacl_volume(directory)
        if expected_dacl != source_dacl:
            raise ValueError("来源 DACL 已变化或缺少原始权限记录")
        if stamp(src)!=expected:
            raise ValueError("原文件已变化")
        names=streams(src)
        original=physical(src).stat()
        with private_output(temporary) as (handle, copied):
            created=stamp(temporary)[:2]
            record_identity(created)
            install_dacl(handle, acl)
            verify_copy_dacl(handle, source_dacl)
            with open(long_name(src), "rb") as stream:
                shutil.copyfileobj(stream,copied)
            copied.flush()
            os.fsync(copied.fileno())
            for name in names:
                if not name:
                    continue
                with open(long_name(src)+name,"rb") as stream, open(long_name(temporary)+name,"xb") as output:
                    shutil.copyfileobj(stream,output)
                    output.flush()
                    os.fsync(output.fileno())
        with metadata_handle(temporary,reserve_name=True,add_member=READ_CONTROL | 1) as handle:
            verify_copy_dacl(handle, source_dacl)
            if stamp(temporary)[:2]!=created:
                raise ValueError("临时文件已被替换")
            os.utime(physical(temporary), ns=(original.st_atime_ns, original.st_mtime_ns))
            if full_digest(temporary) != digest or stamp(src) != expected or full_digest(src) != digest:
                raise ValueError("完整内容和附加数据流校验失败，原文件已保留")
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
