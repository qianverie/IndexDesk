"""Windows handle operations used by the organizer transaction journal."""
from contextlib import ExitStack, contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import msvcrt
import os
from pathlib import Path

from cleanup import BAD_ATTR, check, identity, kernel, metadata_handle, verify_location, win32_path

advapi = ct.WinDLL("advapi32", use_last_error=True)
ntdll = ct.WinDLL("ntdll")
P = ct.c_void_p
READ_CONTROL = 0x20000
WRITE_DAC = 0x40000
PROTECTED_DACL = 0x1000
DACL_INFORMATION = 4
FILE_OBJECT = 1
advapi.GetSecurityInfo.argtypes = [wt.HANDLE, ct.c_int, wt.DWORD] + [ct.POINTER(P)] * 5
advapi.SetSecurityInfo.argtypes = [wt.HANDLE, ct.c_int, wt.DWORD, P, P, P, P]
advapi.GetSecurityDescriptorControl.argtypes = [P, ct.POINTER(wt.WORD), ct.POINTER(wt.DWORD)]
advapi.GetAce.argtypes = [P, wt.DWORD, ct.POINTER(P)]
advapi.GetLengthSid.argtypes = [P]
advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [wt.LPCWSTR, wt.DWORD, ct.POINTER(P), P]
kernel.LocalFree.argtypes = [P]
kernel.GetVolumeInformationByHandleW.argtypes = [wt.HANDLE, wt.LPWSTR, wt.DWORD, P, P, ct.POINTER(wt.DWORD), wt.LPWSTR, wt.DWORD]


@contextmanager
def locked_directories(*paths):
    ancestors = dict.fromkeys(parent for p in paths for parent in (*reversed(p.parents), p))
    with ExitStack() as stack:
        for path in ancestors:
            # A metadata-only open does not participate fully in Windows share checks.
            handle = stack.enter_context(metadata_handle(path, directory=True, reserve_name=True, add_member=0x20))
            basic = ct.create_string_buffer(40)
            check(kernel.GetFileInformationByHandleEx(handle, 0, basic, len(basic)))
            attrs = int.from_bytes(basic.raw[32:36], "little")
            if attrs & BAD_ATTR or not attrs & 0x10:
                raise ValueError("目录为链接、脱机或已发生变化")
        yield


def volume_id(directory):
    with metadata_handle(directory, directory=True) as handle:
        path = ct.create_unicode_buffer(32768)
        length = kernel.GetFinalPathNameByHandleW(handle, path, len(path), 1)  # VOLUME_NAME_GUID
        check(0 < length < len(path))
        return [Path(path.value).drive.casefold(), identity(handle, directory=True)[0][0][:16]]


def require_dacl_volume(handle):
    flags = wt.DWORD()
    check(kernel.GetVolumeInformationByHandleW(handle, None, 0, None, None, ct.byref(flags), None, 0))
    if not flags.value & 8:  # FILE_PERSISTENT_ACLS
        raise ValueError("卷不支持持久文件 DACL，已保留来源")


@contextmanager
def security(handle):
    owner, acl, descriptor = P(), P(), P()
    result = advapi.GetSecurityInfo(handle, FILE_OBJECT, 1 | DACL_INFORMATION,
                                    ct.byref(owner), None, ct.byref(acl), None, ct.byref(descriptor))
    if result:
        raise ct.WinError(result)
    try:
        if not owner.value or not acl.value:
            raise ValueError("无法核实文件所有者或 DACL")
        control, revision = wt.WORD(), wt.DWORD()
        check(advapi.GetSecurityDescriptorControl(descriptor, ct.byref(control), ct.byref(revision)))
        sid = ct.string_at(owner, advapi.GetLengthSid(owner))
        header = ct.string_at(acl, 8)
        digest = hashlib.sha256(sid + header[:2] + header[4:])
        for index in range(int.from_bytes(header[4:6], "little")):
            ace = P()
            check(advapi.GetAce(acl, index, ct.byref(ace)))
            size = int.from_bytes(ct.string_at(ace, 4)[2:], "little")
            entry = bytearray(ct.string_at(ace, size))
            # Windows materializes inherited ACEs as explicit when protecting a copy.
            entry[1] &= ~0x10
            digest.update(entry)
        yield acl, digest.hexdigest(), bool(control.value & PROTECTED_DACL)
    finally:
        kernel.LocalFree(descriptor)


def verify_copy_dacl(handle, expected):
    require_dacl_volume(handle)
    with security(handle) as (_, digest, protected):
        if not expected or digest != expected or not protected:
            raise ValueError("副本的所有者、DACL 或继承保护已变化，已保留来源")


class SecurityAttributes(ct.Structure):
    _fields_ = [("length", wt.DWORD), ("descriptor", P), ("inherit", wt.BOOL)]


@contextmanager
def private_output(path):
    # Only the owner can access the new, empty object until the source DACL is installed.
    descriptor = P()
    check(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:P(A;;FA;;;OW)", 1, ct.byref(descriptor), None))
    try:
        attributes = SecurityAttributes(ct.sizeof(SecurityAttributes), descriptor, False)
        handle = kernel.CreateFileW(win32_path(path), 0x40000000 | READ_CONTROL | WRITE_DAC, 3,
                                    ct.byref(attributes), 1, 0x80, None)  # CREATE_NEW
        check(handle != wt.HANDLE(-1).value)
    finally:
        kernel.LocalFree(descriptor)
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_WRONLY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "wb") as output:
        yield handle, output


def install_dacl(handle, acl):
    result = advapi.SetSecurityInfo(handle, FILE_OBJECT, DACL_INFORMATION | 0x80000000,
                                    None, None, acl, None)  # PROTECTED_DACL_SECURITY_INFORMATION
    if result:
        raise ct.WinError(result)


class UnicodeString(ct.Structure):
    _fields_ = [("length", wt.USHORT), ("maximum", wt.USHORT), ("buffer", wt.LPWSTR)]


class ObjectAttributes(ct.Structure):
    _fields_ = [("length", wt.ULONG), ("parent", wt.HANDLE), ("name", ct.POINTER(UnicodeString)),
                ("flags", wt.ULONG), ("security", P), ("qos", P)]


ntdll.NtCreateFile.argtypes = [ct.POINTER(wt.HANDLE), wt.DWORD, ct.POINTER(ObjectAttributes), P, P,
                               wt.ULONG, wt.ULONG, wt.ULONG, wt.ULONG, P, wt.ULONG]
ntdll.RtlNtStatusToDosError.argtypes = [wt.LONG]


@contextmanager
def create_directory(path):
    """FILE_CREATE returns the new directory handle with rename/delete sharing denied."""
    with metadata_handle(path.parent, directory=True, reserve_name=True) as parent:
        size = len(path.name.encode("utf-16-le"))
        name = UnicodeString(size, size, path.name)
        attributes = ObjectAttributes(ct.sizeof(ObjectAttributes), parent, ct.pointer(name), 0x40, None, None)
        handle = wt.HANDLE()
        status_block = (ct.c_size_t * 2)()
        status = ntdll.NtCreateFile(ct.byref(handle), 0x1000A0, ct.byref(attributes), status_block,
                                    None, 0, 3, 2, 0x21, None, 0)
        if status < 0:
            raise ct.WinError(ntdll.RtlNtStatusToDosError(status))
        try:
            verify_location(handle, path)
            yield identity(handle, directory=True)[0][0]
        finally:
            kernel.CloseHandle(handle)


def remove_empty_directory(path, expected):
    with metadata_handle(path, exclusive=True, directory=True) as handle:
        native = bytes.fromhex(identity(handle, directory=True)[0][0])
        if expected == [int.from_bytes(native[:8], "little"), int.from_bytes(native[8:], "little")]:
            disposition = ct.c_ubyte(1)
            check(kernel.SetFileInformationByHandle(handle, 4, ct.byref(disposition), ct.sizeof(disposition)))
