"""Optional standalone Windows-key gesture for the launcher."""
import ctypes
from ctypes import wintypes

VK_LWIN = 0x5B
VK_RWIN = 0x5C
WIN_KEYS = (VK_LWIN, VK_RWIN)
MODIFIERS = (0x10, 0x11, 0x12)  # Shift, Control, Alt
WH_KEYBOARD_LL = 13
LLKHF_INJECTED = 0x10
LLKHF_ALTDOWN = 0x20
KEY_DOWN = (0x100, 0x104)
KEY_UP = (0x101, 0x105)
KEYEVENTF_EXTENDEDKEY = 1
KEYEVENTF_KEYUP = 2
INPUT_KEYBOARD = 1
DUMMY_KEY = 0xFF
INPUT_TAG = 0x4944574B

ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class KeyboardEvent(ctypes.Structure):
    _fields_ = [
        ("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("extra", ULONG_PTR),
    ]


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("extra", ULONG_PTR),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ULONG_PTR),
    ]


class InputData(ctypes.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class Input(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("kind", wintypes.DWORD), ("data", InputData)]


class WinTap:
    def __init__(self):
        self.armed = None

    def observe(self, key, released, blocked=False, injected=False, repeat=False):
        if injected or key not in WIN_KEYS:
            self.armed = None
            return False
        if released:
            matched = self.armed == key
            self.armed = None
            return matched and not blocked
        if blocked or (self.armed is not None and self.armed != key):
            self.armed = None
        elif not repeat:
            self.armed = key
        return False


class WindowsKeyHook:
    def __init__(self, activate):
        self.activate = activate
        self.gesture = WinTap()
        self.handle = None
        self.callback = HOOKPROC(self._on_event)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        self.kernel.GetModuleHandleW.restype = wintypes.HMODULE
        self.user.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        self.user.SetWindowsHookExW.restype = wintypes.HANDLE
        self.user.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        self.user.UnhookWindowsHookEx.restype = wintypes.BOOL
        self.user.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        self.user.CallNextHookEx.restype = LRESULT
        self.user.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user.GetAsyncKeyState.restype = ctypes.c_short
        self.user.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
        self.user.SendInput.restype = wintypes.UINT

    def set_enabled(self, enabled):
        if enabled and not self.handle:
            self.gesture = WinTap()
            module = self.kernel.GetModuleHandleW(None)
            self.handle = self.user.SetWindowsHookExW(WH_KEYBOARD_LL, self.callback, module, 0)
        elif not enabled and self.handle:
            self.user.UnhookWindowsHookEx(self.handle)
            self.handle = None
            self.gesture = WinTap()
        return bool(self.handle)

    def _pressed(self, key):
        return bool(self.user.GetAsyncKeyState(key) & 0x8000)

    def _replace_release(self, event):
        # Cancel the shell's bare-modifier action, then deliver a matching Win release.
        batch = (Input * 3)()
        for item, key, scan, flags in zip(
            batch,
            (DUMMY_KEY, DUMMY_KEY, event.vk),
            (0, 0, event.scan),
            (0, KEYEVENTF_KEYUP, KEYEVENTF_KEYUP | KEYEVENTF_EXTENDEDKEY),
        ):
            item.kind = INPUT_KEYBOARD
            item.keyboard = KeyboardInput(key, scan, flags, 0, INPUT_TAG)
        return self.user.SendInput(len(batch), batch, ctypes.sizeof(Input)) == len(batch)

    def _on_event(self, code, message, address):
        try:
            if code == 0 and message in KEY_DOWN + KEY_UP:
                event = ctypes.cast(address, ctypes.POINTER(KeyboardEvent)).contents
                if event.extra != INPUT_TAG:
                    injected = bool(event.flags & LLKHF_INJECTED)
                    released = message in KEY_UP
                    blocked = repeat = False
                    if event.vk in WIN_KEYS and not injected:
                        other = VK_RWIN if event.vk == VK_LWIN else VK_LWIN
                        blocked = bool(event.flags & LLKHF_ALTDOWN) or self._pressed(other) or any(
                            self._pressed(key) for key in MODIFIERS
                        )
                        repeat = not released and self._pressed(event.vk)
                    if self.gesture.observe(event.vk, released, blocked, injected, repeat):
                        if self._replace_release(event):
                            self.activate()
                            return 1
        except Exception:
            self.gesture = WinTap()
        return self.user.CallNextHookEx(self.handle, code, message, address)
