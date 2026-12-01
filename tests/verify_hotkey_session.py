from ctypes import wintypes
import ctypes,os,sys,time,threading
from pathlib import Path
from tempfile import TemporaryDirectory

app=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(app))
import launcher_hotkey as helper
from preferences import Preferences

user=ctypes.WinDLL("user32",use_last_error=True)
kernel=ctypes.WinDLL("kernel32",use_last_error=True)
user.CreateDesktopW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p]
user.CreateDesktopW.restype=wintypes.HANDLE
user.CloseDesktop.argtypes=[wintypes.HANDLE]
user.SetThreadDesktop.argtypes=[wintypes.HANDLE]
user.GetThreadDesktop.argtypes=[wintypes.DWORD]
user.GetThreadDesktop.restype=wintypes.HANDLE
user.GetForegroundWindow.restype=wintypes.HWND
user.PostThreadMessageW.argtypes=[wintypes.DWORD,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
owner=kernel.GetCurrentThreadId()
original=user.GetThreadDesktop(owner)
foreground=user.GetForegroundWindow()
hidden=user.CreateDesktopW("IndexDeskHookTest-"+str(os.getpid()),None,None,0,0x1ff,None)
if not hidden:
    raise ctypes.WinError(ctypes.get_last_error())
installed=[]
opened=[]
failures=[]
try:
    if not user.SetThreadDesktop(hidden):
        raise ctypes.WinError(ctypes.get_last_error())
    class ObservedHook(helper.WindowsKeyHook):
        def set_enabled(self,enabled):
            if enabled and (True,False) not in installed:
                installed.append((True,False))
                return False
            actual=super().set_enabled(enabled)
            installed.append((enabled,actual))
            return actual
    helper.WindowsKeyHook=ObservedHook
    helper.summon=lambda data,user,preload=False,toggle=False:opened.append((preload,toggle))
    helper.HELPER_EVENT += ".Test." + str(os.getpid())
    helper.FALLBACK_KEY=0x87  # This isolated desktop test does not reserve the user's shortcut.
    with TemporaryDirectory(dir="work",prefix="win-hidden-desktop-") as tmp:
        path=Path(tmp).resolve()
        sys.argv=["launcher_hotkey.py",str(path)]
        preferences=Preferences(path)
        blocked=threading.Event()
        def until(condition,label):
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                if condition():
                    return
                time.sleep(.025)
            raise AssertionError(label)
        def orchestrate():
            try:
                assert user.SetThreadDesktop(hidden)
                assert user.RegisterHotKey(None,99,helper.FALLBACK_MODIFIERS,helper.FALLBACK_KEY)
                blocked.set()
                until(lambda:(False,False) in installed,"default disabled")
                assert helper.main()==0  # duplicate process entry does not acquire another hook
                preferences.save({"win_key_launcher":True})
                until(lambda:(True,True) in installed,"native hook handle")
                until(lambda:(True,False) in opened,"warm preload after hook retry")
                assert user.PostThreadMessageW(owner,helper.WM_HOTKEY,helper.HOTKEY_ID,0)
                assert user.PostThreadMessageW(owner,helper.WIN_TAP,0,0)
                until(lambda:opened.count((False,True))==1,"single Win toggle with fallback held by another app")
                assert (False,False) not in opened
                assert user.UnregisterHotKey(None,99)
                def reclaimed():
                    if user.RegisterHotKey(None,99,helper.FALLBACK_MODIFIERS,helper.FALLBACK_KEY):
                        user.UnregisterHotKey(None,99)
                        return False
                    return ctypes.get_last_error()==1409
                until(reclaimed,"native fallback registration recovered")
                preferences.save({"win_key_launcher":False})
                until(lambda:installed[-1]==(False,False),"native hook removed")
                assert user.PostThreadMessageW(owner,helper.WM_HOTKEY,helper.HOTKEY_ID,0)
                until(lambda:opened.count((False,True))==2,"fallback still toggles with single Win disabled")
            except Exception as error:
                failures.append(error)
            finally:
                user.PostThreadMessageW(owner,0x12,0,0)
        worker=threading.Thread(target=orchestrate,daemon=True)
        worker.start()
        assert blocked.wait(3)
        assert helper.main()==0
        worker.join(timeout=1)
        assert not worker.is_alive() and not failures,failures
finally:
    user.SetThreadDesktop(original)
    user.CloseDesktop(hidden)
assert user.GetForegroundWindow()==foreground
print("PASS fallback conflict, singleton, hook installation retry, preload, fallback reacquisition, hook teardown and both launcher routes on isolated desktop")
