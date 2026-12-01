import ctypes
import struct
import uuid
import zlib
from ctypes import wintypes as win

from library import VIRTUAL_PREFIX, local_path


class GUID(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]


class Bitmap(ctypes.Structure):
    _fields_ = [
        ("kind", win.LONG), ("width", win.LONG), ("height", win.LONG), ("stride", win.LONG),
        ("planes", win.WORD), ("bits_per_pixel", win.WORD), ("pixels", ctypes.c_void_p),
    ]


class BitmapHeader(ctypes.Structure):
    _fields_ = [
        ("size", win.DWORD), ("width", win.LONG), ("height", win.LONG),
        ("planes", win.WORD), ("bits", win.WORD), ("compress", win.DWORD),
        ("image_size", win.DWORD), ("x_resolution", win.LONG), ("y_resolution", win.LONG),
        ("colors", win.DWORD), ("important", win.DWORD),
    ]


class Size(ctypes.Structure):
    _fields_ = [("cx", win.LONG), ("cy", win.LONG)]


HR = win.LONG
FACTORY_ID = GUID.from_buffer_copy(uuid.UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b").bytes_le)
shell = ctypes.windll.shell32
gdi = ctypes.windll.gdi32
user = ctypes.windll.user32
ole = ctypes.windll.ole32
kernel = ctypes.windll.kernel32

shell.SHCreateItemFromParsingName.argtypes = (
    win.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p),
)
shell.SHCreateItemFromParsingName.restype = HR
gdi.GetObjectW.argtypes = (win.HANDLE, ctypes.c_int, ctypes.c_void_p)
gdi.GetObjectW.restype = ctypes.c_int
gdi.GetDIBits.argtypes = (win.HDC, win.HBITMAP, win.UINT, win.UINT, ctypes.c_void_p, ctypes.c_void_p, win.UINT)
gdi.GetDIBits.restype = ctypes.c_int
gdi.DeleteObject.argtypes = (win.HANDLE,)
gdi.DeleteObject.restype = win.BOOL
user.GetDC.argtypes = (win.HWND,)
user.GetDC.restype = win.HDC
user.ReleaseDC.argtypes = (win.HWND, win.HDC)
user.ReleaseDC.restype = ctypes.c_int
kernel.GetFileAttributesW.argtypes = (win.LPCWSTR,)
kernel.GetFileAttributesW.restype = win.DWORD
ole.CoInitializeEx.argtypes = (ctypes.c_void_p, win.DWORD)
ole.CoInitializeEx.restype = HR
ole.CoUninitialize.argtypes = ()
ole.CoUninitialize.restype = None
GET_IMAGE = ctypes.WINFUNCTYPE(HR, ctypes.c_void_p, Size, win.DWORD, ctypes.POINTER(win.HBITMAP))
RELEASE = ctypes.WINFUNCTYPE(win.ULONG, ctypes.c_void_p)
SIIGBF_ICONONLY = 4
SIIGBF_THUMBNAILONLY = 8
SIIGBF_INCACHEONLY = 16
FILE_RECALL_OR_OFFLINE = 0x00441000


def png_chunk(kind, data):
    block = kind + data
    return struct.pack(">I", len(data)) + block + struct.pack(">I", zlib.crc32(block))


def bitmap_png(bitmap_handle):
    bitmap = Bitmap()
    if not gdi.GetObjectW(bitmap_handle, ctypes.sizeof(bitmap), ctypes.byref(bitmap)):
        return None
    width, height = bitmap.width, bitmap.height
    if not (0 < width <= 256 and 0 < height <= 256):
        return None
    header = BitmapHeader(ctypes.sizeof(BitmapHeader), width, -height, 1, 32)
    buffer = (ctypes.c_ubyte * (width * height * 4))()
    dc = user.GetDC(None)
    if not dc:
        return None
    try:
        if gdi.GetDIBits(dc, bitmap_handle, 0, height, buffer, ctypes.byref(header), 0) != height:
            return None
    finally:
        user.ReleaseDC(None, dc)
    pixels = bytes(buffer)
    rgba = bytearray(len(pixels))
    rgba[0::4], rgba[1::4], rgba[2::4] = pixels[2::4], pixels[1::4], pixels[0::4]
    alpha = pixels[3::4]
    rgba[3::4] = alpha if any(alpha) else b"\xff" * (width * height)
    stride = width * 4
    scanlines = b"".join(b"\x00" + rgba[offset:offset + stride] for offset in range(0, len(rgba), stride))
    return b"\x89PNG\r\n\x1a\n" + b"".join((
        png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)),
        png_chunk(b"IDAT", zlib.compress(scanlines, level=3)),
        png_chunk(b"IEND", b""),
    ))


def thumbnail(path, kind, edge=118, only_thumbnail=False):
    if not path or not (local_path(path) or path.startswith(VIRTUAL_PREFIX)):
        return None
    status = ole.CoInitializeEx(None, 2)
    if status < 0:
        return None
    item = ctypes.c_void_p()
    try:
        if shell.SHCreateItemFromParsingName(path, None, ctypes.byref(FACTORY_ID), ctypes.byref(item)) < 0:
            return None
        methods = ctypes.cast(item, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        try:
            flags = SIIGBF_ICONONLY if kind == "应用" else (SIIGBF_THUMBNAILONLY if only_thumbnail else 0)
            if local_path(path):
                attributes = kernel.GetFileAttributesW(path)
                if attributes == 0xffffffff:
                    return None
                if attributes & FILE_RECALL_OR_OFFLINE:
                    flags |= SIIGBF_INCACHEONLY
            bitmap = win.HBITMAP()
            if GET_IMAGE(methods[3])(item, Size(edge, edge), flags, ctypes.byref(bitmap)) != 0:
                return None
            try:
                return bitmap_png(bitmap)
            finally:
                gdi.DeleteObject(bitmap)
        finally:
            RELEASE(methods[2])(item)
    finally:
        ole.CoUninitialize()
