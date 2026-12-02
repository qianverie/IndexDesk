"""Optional Windows notification-area presence using the existing WinForms loop."""
import logging
import sqlite3
from threading import Thread


class InboxTray:
    def __init__(self, form, icon_path, count_files, preferences):
        from System.Drawing import Icon
        from System.Windows.Forms import ContextMenuStrip, NotifyIcon, Timer

        self.form = form
        self.count_files = count_files
        self.enabled = True
        self.exiting = False
        self.checking = False
        self.preferences = preferences
        self.above_threshold = False
        self.image = Icon(str(icon_path))
        self.icon = NotifyIcon()
        self.menu = ContextMenuStrip()
        self.menu.Items.Add("打开 IndexDesk").Click += self.open
        self.menu.Items.Add("退出 IndexDesk").Click += self.exit
        self.icon.ContextMenuStrip = self.menu
        self.icon.Icon = self.image
        self.icon.Text = "IndexDesk"
        self.icon.MouseClick += self.clicked
        self.icon.BalloonTipClicked += self.open
        self.icon.Visible = True
        self.timer = Timer()
        self.timer.Interval = 15 * 60 * 1000
        self.timer.Tick += self.tick
        self.timer.Start()
        form.FormClosing += self.hide_on_close
        form.FormClosed += self.dispose

    def clicked(self, sender, event):
        from System.Windows.Forms import MouseButtons
        if event.Button==MouseButtons.Left:
            self.open(sender,event)

    def open(self, _sender, _event):
        from launcher_signal import GWL_EXSTYLE, WS_EX_NOACTIVATE, foreground, user
        hwnd=self.form.Handle.ToInt64()
        self.form.pywebview_window.focus = True
        user.SetWindowLongW(hwnd,GWL_EXSTYLE,user.GetWindowLongW(hwnd,GWL_EXSTYLE) & ~WS_EX_NOACTIVATE)
        if not self.form.Visible:
            self.form.Show()
        foreground(hwnd)

    def exit(self, _sender, _event):
        self.exiting = True
        try:
            self.form.Close()
        finally:
            self.exiting = False

    def hide_on_close(self, _sender, event):
        from System.Windows.Forms import CloseReason
        if not event.Cancel and not self.exiting and event.CloseReason==CloseReason.UserClosing:
            event.Cancel = True
            self.form.Hide()

    def tick(self, _sender, _event):
        if self.enabled and not self.checking:
            self.checking = True
            Thread(target=self.check, name="organizer-reminder", daemon=True).start()

    def check(self):
        from System import Action, InvalidOperationException
        count = None
        try:
            count = self.count_files()
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            pass  # Retry transient filesystem, configuration or database errors next tick.
        finally:
            if self.enabled:
                try:
                    self.form.BeginInvoke(Action(lambda: self.notify(count)))
                except InvalidOperationException:
                    self.checking = False  # The form no longer has a usable handle.

    def notify(self, count):
        from System.Windows.Forms import ToolTipIcon
        self.checking = False
        if not self.enabled or count is None:
            return
        above = count > 30
        if above and not self.above_threshold:
            try:
                self.preferences.show_tray_notice(lambda: self.icon.ShowBalloonTip(
                    5000,"IndexDesk",f"桌面有 {count} 个可归档文件，点击查看。",ToolTipIcon.Info))
            except Exception:
                logging.getLogger(__name__).warning("托盘提示失败，将在下次检查时重试",exc_info=True)
                return
        self.above_threshold = above

    def dispose(self, *_):
        if not self.enabled:
            return
        self.enabled = False
        self.form.FormClosing -= self.hide_on_close
        self.form.FormClosed -= self.dispose
        self.timer.Stop()
        self.timer.Dispose()
        self.icon.Visible = False
        self.icon.Dispose()
        self.menu.Dispose()
        self.image.Dispose()
