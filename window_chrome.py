import ctypes
from ctypes import wintypes as win


user32 = ctypes.windll.user32
comctl = ctypes.windll.comctl32
LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
SUBCLASS = ctypes.WINFUNCTYPE(LRESULT, win.HWND, win.UINT, WPARAM, LPARAM, WPARAM, WPARAM)


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", win.DWORD), ("monitor", win.RECT), ("work", win.RECT), ("flags", win.DWORD)]


comctl.SetWindowSubclass.argtypes = (win.HWND, SUBCLASS, WPARAM, WPARAM)
comctl.SetWindowSubclass.restype = win.BOOL
comctl.DefSubclassProc.argtypes = (win.HWND, win.UINT, WPARAM, LPARAM)
comctl.DefSubclassProc.restype = LRESULT
comctl.RemoveWindowSubclass.argtypes = (win.HWND, SUBCLASS, WPARAM)
comctl.RemoveWindowSubclass.restype = win.BOOL
user32.IsZoomed.argtypes = (win.HWND,)
user32.IsZoomed.restype = win.BOOL
user32.MonitorFromWindow.argtypes = (win.HWND, win.DWORD)
user32.MonitorFromWindow.restype = win.HMONITOR
user32.GetMonitorInfoW.argtypes = (win.HMONITOR, ctypes.POINTER(MonitorInfo))
user32.GetMonitorInfoW.restype = win.BOOL
user32.GetWindowLongW.argtypes = (win.HWND, ctypes.c_int)
user32.GetWindowLongW.restype = win.LONG
user32.SetWindowLongW.argtypes = (win.HWND, ctypes.c_int, win.LONG)
user32.SetWindowLongW.restype = win.LONG
user32.SetWindowPos.argtypes = (win.HWND, win.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, win.UINT)
user32.SetWindowPos.restype = win.BOOL
user32.SendMessageW.argtypes = (win.HWND, win.UINT, WPARAM, LPARAM)
user32.SendMessageW.restype = LRESULT
user32.GetCursorPos.argtypes = (ctypes.POINTER(win.POINT),)
user32.GetCursorPos.restype = win.BOOL

class StyleChange(ctypes.Structure):
    _fields_ = [("old",win.DWORD),("new",win.DWORD)]


GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WM_STYLECHANGING = 0x007C
WS_CAPTION = 0x00C00000
RESIZABLE_STYLE = 0x00040000 | 0x00080000 | 0x00010000 | 0x00020000
WM_NCCALCSIZE = 0x0083
WM_NCDESTROY = 0x0082
WM_NCLBUTTONDOWN = 0x00A1
FRAME_CHANGED = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
HIT = {"drag":2,"w":10,"e":11,"n":12,"nw":13,"ne":14,"s":15,"sw":16,"se":17}


class WindowChrome:
    def __init__(self):
        self.handle = None
        self.activation_blocked = None
        self.callback = SUBCLASS(self._window_message)

    def guard_activation(self,form,blocked):
        self.activation_blocked = blocked

        def apply(*_):
            if self.activation_blocked():
                self.attach(form)
                handle = form.Handle.ToInt64()
                style = user32.GetWindowLongW(handle,GWL_EXSTYLE)
                user32.SetWindowLongW(handle,GWL_EXSTYLE,style | WS_EX_NOACTIVATE)

        form.HandleCreated += apply
        apply()

    def attach(self, form):
        handle = form.Handle.ToInt64()
        if self.handle == handle:
            return
        if not comctl.SetWindowSubclass(handle,self.callback,1,0):
            raise OSError("无法初始化无边框窗口")
        self.handle = handle
        style = user32.GetWindowLongW(handle,GWL_STYLE)
        user32.SetWindowLongW(handle,GWL_STYLE,(style | RESIZABLE_STYLE) & ~WS_CAPTION)
        user32.SetWindowPos(handle,None,0,0,0,0,FRAME_CHANGED)

    def _window_message(self, handle, message, wparam, lparam, ident, data):
        if (message==WM_STYLECHANGING and ctypes.c_int(wparam).value==GWL_EXSTYLE and lparam
            and self.activation_blocked and self.activation_blocked()):
            change = ctypes.cast(lparam,ctypes.POINTER(StyleChange)).contents
            change.new |= WS_EX_NOACTIVATE
            return 0
        if message == WM_NCCALCSIZE:
            if lparam and user32.IsZoomed(handle):
                monitor = user32.MonitorFromWindow(handle,2)
                info = MonitorInfo(ctypes.sizeof(MonitorInfo))
                if monitor and user32.GetMonitorInfoW(monitor,ctypes.byref(info)):
                    ctypes.memmove(lparam,ctypes.byref(info.work),ctypes.sizeof(win.RECT))
            return 0
        if message == WM_NCDESTROY:
            comctl.RemoveWindowSubclass(handle,self.callback,ident)
            self.handle = None
        return comctl.DefSubclassProc(handle,message,wparam,lparam)

    def gesture(self, direction):
        handle = self.handle
        if handle and direction in HIT and (direction == "drag" or not user32.IsZoomed(handle)):
            position = win.POINT()
            user32.GetCursorPos(ctypes.byref(position))
            coordinates = (position.x & 0xffff) | ((position.y & 0xffff) << 16)
            user32.ReleaseCapture()
            user32.SendMessageW(handle,WM_NCLBUTTONDOWN,HIT[direction],coordinates)

    def zoomed(self):
        return bool(self.handle and user32.IsZoomed(self.handle))
