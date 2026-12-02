import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop import Desktop
import launcher_hotkey
import main
from organizer import Organizer
from preferences import Preferences
from tray import InboxTray


class TrayTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name)
        system = SimpleNamespace(Action=lambda fn: fn, InvalidOperationException=RuntimeError)
        self.forms = MagicMock()
        self.drawing = MagicMock()
        self.enterContext(patch.dict(sys.modules, {
            "System": system, "System.Drawing": self.drawing, "System.Windows.Forms": self.forms,
        }))
        self.form = MagicMock(IsDisposed=False, InvokeRequired=False, Visible=False)
        self.form.BeginInvoke.side_effect = lambda fn: fn()
        self.desktop = Desktop.__new__(Desktop)
        self.desktop._window = SimpleNamespace(native=self.form)
        self.desktop._preferences = Preferences(self.data)
        self.desktop._organizer = Mock()
        self.desktop._tray = None
        self.desktop.start_hotkeys = Mock()

    def enable(self):
        self.desktop.save_preferences({"tray_reminders": True})
        return self.desktop._tray

    def test_defaults_opt_in_disable_and_existing_preferences(self):
        self.desktop._sync_tray()
        self.assertIsNone(self.desktop._tray)
        self.assertFalse(self.desktop.preferences()["win_key_launcher"])
        self.assertFalse(self.desktop.preferences()["tray_reminders"])
        tray = self.enable()
        self.desktop._sync_tray()
        self.assertIs(self.desktop._tray, tray)
        self.forms.NotifyIcon.assert_called_once_with()
        self.assertEqual(tray.timer.Interval, 900000)
        self.desktop.start_hotkeys.assert_not_called()
        self.assertTrue(Preferences(self.data).read()["tray_reminders"])
        self.desktop.save_preferences({"tray_reminders": False})
        self.assertIsNone(self.desktop._tray)
        self.assertFalse(tray.icon.Visible)
        tray.dispose()
        for resource in (tray.timer, tray.icon, tray.image, tray.menu):
            resource.Dispose.assert_called_once_with()
        tray.timer.Stop.assert_called_once_with()
        # A profile from before tray reminders existed retains its explicit Win setting.
        self.desktop._preferences.path.write_text(json.dumps({"win_key_launcher": True}), "utf8")
        result = self.desktop.save_preferences({"auto_refresh": False})
        self.assertTrue(result["win_key_launcher"])
        self.assertFalse(result["tray_reminders"])

    def test_threshold_edges_cooldown_and_late_result(self):
        tray = self.enable()
        with patch("preferences.monotonic", return_value=100) as clock:
            tray.notify(30)
            tray.icon.ShowBalloonTip.assert_not_called()
            tray.notify(31)
            tray.notify(35)
            tray.notify(30)
            tray.notify(32)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count, 1)
            clock.return_value += 86400
            tray.notify(29)
            tray.notify(32)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count, 2)
            tray.dispose()
            tray.notify(0)
            clock.return_value += 86400
            tray.notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count, 2)
            with patch("tray.Thread") as thread:
                tray.tick(None, None)
                thread.assert_not_called()

    def test_re_enable_and_restart_keep_cooldown(self):
        with patch("preferences.time", return_value=200000) as wall, patch("preferences.monotonic", return_value=10) as ticks:
            tray = self.enable()
            tray.notify(31)
            self.desktop.save_preferences({"tray_reminders":False})
            self.enable().notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count,1)
            self.desktop.save_preferences({"tray_reminders":False})
            self.desktop._preferences = Preferences(self.data)
            wall.return_value += 86399
            reopened = self.enable()
            reopened.notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count,1)
            reopened.notify(0)
            ticks.return_value += 1
            reopened.notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count,2)

    def test_backwards_wall_clock_and_in_session_jump(self):
        with patch("preferences.time", return_value=200000) as wall, patch("preferences.monotonic", return_value=10) as ticks:
            tray = self.enable()
            tray.notify(31)
            self.desktop.save_preferences({"tray_reminders":False})
            self.desktop._preferences = Preferences(self.data)
            wall.return_value -= 1000000
            tray = self.enable()
            tray.notify(31)
            wall.return_value += 10000000
            tray.notify(0)
            tray.notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count,1)
            ticks.return_value += 86400
            tray.notify(0)
            tray.notify(31)
            self.assertEqual(tray.icon.ShowBalloonTip.call_count,2)

    def test_notification_and_storage_failure(self):
        tray = self.enable()
        success = self.data / "tray-last-notice"
        pending = self.data / "tray-pending-notice"
        tray.notify(None)
        with patch("preferences.os.replace",side_effect=OSError("read only")), self.assertLogs("tray"):
            tray.notify(31)
        tray.icon.ShowBalloonTip.assert_not_called()
        self.assertFalse(success.exists() or pending.exists())
        tray.icon.ShowBalloonTip.side_effect = RuntimeError("no shell")
        with self.assertLogs("tray"):
            tray.notify(31)
        self.assertFalse(success.exists() or pending.exists())
        tray.icon.ShowBalloonTip.side_effect = None
        replace = os.replace
        def fail_commit(src, dest):
            if dest == success:
                raise OSError("no space")
            replace(src, dest)
        with patch("preferences.os.replace",side_effect=fail_commit), self.assertLogs("tray"):
            tray.notify(31)
        self.assertTrue(pending.is_file())
        self.assertFalse(success.exists())
        self.desktop.save_preferences({"tray_reminders":False})
        self.desktop._preferences = Preferences(self.data)
        self.enable().notify(31)
        self.assertEqual(tray.icon.ShowBalloonTip.call_count,2)

    def test_count_retries_after_database_lock(self):
        tray = self.enable()
        tray.count_files.side_effect = [sqlite3.OperationalError("database is locked"), 31]
        with patch("tray.Thread") as thread:
            tray.tick(None, None)
            tray.tick(None, None)
            thread.assert_called_once()
            tray.check()
            self.assertFalse(tray.checking)
            tray.tick(None, None)
            self.assertEqual(thread.call_count, 2)
            tray.check()
            tray.icon.ShowBalloonTip.assert_called_once()

    def test_click_and_closing_reasons(self):
        tray = self.enable()
        with patch("launcher_signal.user") as user, patch("launcher_signal.foreground") as foreground:
            tray.clicked(None, SimpleNamespace(Button=self.forms.MouseButtons.Right))
            foreground.assert_not_called()
            tray.clicked(None, SimpleNamespace(Button=self.forms.MouseButtons.Left))
            self.form.Show.assert_called_once_with()
            foreground.assert_called_once_with(self.form.Handle.ToInt64())
            user.SetWindowLongW.assert_called_once()
            self.assertTrue(self.form.pywebview_window.focus)
        closing = SimpleNamespace(Cancel=False, CloseReason=self.forms.CloseReason.UserClosing)
        tray.hide_on_close(None, closing)
        self.assertTrue(closing.Cancel)
        self.form.Hide.assert_called_once_with()
        closing.Cancel = False
        self.form.Close.side_effect = lambda: tray.hide_on_close(None, closing)
        tray.exit(None, None)
        self.assertFalse(closing.Cancel)
        closing.CloseReason = self.forms.CloseReason.WindowsShutDown
        tray.hide_on_close(None, closing)
        self.assertFalse(closing.Cancel)

    def test_main_listener_requires_explicit_hotkey_setting_or_option(self):
        for tray, win, args in [(False, False, []), (True, False, []),
                               (False, True, []), (False, False, ["--session-hotkeys"])]:
            with self.subTest(tray=tray, win=win, args=args):
                self.desktop._preferences.save({"win_key_launcher": win, "tray_reminders": tray})
                signal = Mock(existing=False)
                desktop = Mock()
                desktop.preferences.side_effect = self.desktop.preferences
                desktop.run.side_effect = lambda start_hook, **_: start_hook()
                with (patch.object(sys, "argv", ["main.py", "--data-dir", str(self.data), *args]),
                      patch("launcher_signal.LauncherSignal", return_value=signal),
                      patch("desktop.Desktop", return_value=desktop), patch("threading.Thread") as thread,
                      patch("main.Catalog"), patch("main.Library"), patch("main.Everything")):
                    main.main()
                    targets = [entry.kwargs["target"] for entry in thread.call_args_list]
                    self.assertEqual(targets, [signal.watch] + ([launcher_hotkey.main] if win or args else []))

    def test_normal_launch_and_launcher_requests_keep_distinct_destinations(self):
        for existing in (False, True):
            for args in ([], ["--launcher"], ["--preload"]):
                with (self.subTest(existing=existing,args=args),
                      patch.object(sys,"argv",["main.py","--data-dir",str(self.data),*args]),
                      patch("launcher_signal.LauncherSignal") as signal_class,
                      patch("desktop.Desktop") as desktop_class):
                    signal=signal_class.return_value
                    signal.existing=existing
                    main.main()
                    if existing:
                        desktop_class.assert_not_called()
                        if args==["--preload"]:
                            signal.activate.assert_not_called()
                        else:
                            signal.activate.assert_called_once_with(organizer=not args)
                        signal.close.assert_called_once()
                    else:
                        options=desktop_class.return_value.run.call_args.kwargs
                        self.assertEqual((options["organizer"],options["launcher"],options["background"]),
                                         (not args,args==["--launcher"],args==["--preload"]))

    def test_fallback_listener_installs_low_level_hook_only_for_saved_true(self):
        prefs = self.desktop._preferences
        user = MagicMock()
        user.SetTimer.return_value = 17
        states = iter([False, True, False])

        def next_message(pointer, *_):
            enabled = next(states, None)
            if enabled is None:
                user.UnhookWindowsHookEx.assert_called_once()
                return 0
            if enabled:
                user.SetWindowsHookExW.assert_not_called()
            prefs.save({"win_key_launcher": enabled})
            pointer._obj.message = launcher_hotkey.WM_TIMER
            pointer._obj.wParam = 17
            return 1

        user.GetMessageW.side_effect = next_message
        with patch("ctypes.WinDLL", return_value=user), patch("launcher_hotkey.Thread") as thread:
            self.assertEqual(launcher_hotkey.run_hotkeys(self.data), 0)
        user.SetWindowsHookExW.assert_called_once()
        user.UnhookWindowsHookEx.assert_called_once_with(user.SetWindowsHookExW.return_value)
        user.UnregisterHotKey.assert_called_once()
        user.KillTimer.assert_called_once_with(None, 17)
        thread.assert_called_once()

    def test_desktop_count_uses_archivable_files_only(self):
        root = self.data / "Desktop"
        root.mkdir()
        for name in ("one.txt", "kept.txt", "setup.msi", "game.lnk", "current.torrent", "current.mp4"):
            (root / name).write_bytes(b"fixture")
        (self.data / "outside.txt").touch()
        org = Organizer(self.data, kept=lambda _: {root / "kept.txt"})
        config = dict(inboxes=[str(root)], archive=str(self.data / "archive"), days=0, installerDays=0,
                      installerExtensions=["msi"], excludeExtensions=[], exclude=[], mapping={})
        with (patch("organizer.defaults", return_value={"inboxes": [str(root)]}),
              patch.object(org, "config", return_value=config),
              patch("organizer.protected_directory", return_value=False)):
            self.assertEqual(org.desktop_suggestions(), 1)
            config["inboxes"] = [str(root).swapcase()]
            self.assertEqual(org.desktop_suggestions(), 1)
            config["inboxes"] = [str(self.data / "Downloads")]
            self.assertEqual(org.desktop_suggestions(), 0)
            self.assertFalse((self.data / "archive").exists())
            self.assertEqual(org.proposals, {})
