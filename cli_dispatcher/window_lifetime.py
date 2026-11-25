"""Views may hide; only an explicit tray Exit ends the existing application."""
import threading


class WindowLifetime:
    def __init__(self, main, panel, may_exit, defer=None):
        self.main, self.panel, self.may_exit = main, panel, may_exit
        self.exiting = threading.Event()
        self._exit_lock = threading.Lock()
        self.tray = None
        self.defer = defer or self._defer

    @staticmethod
    def _defer(action):
        threading.Thread(target=action, name='bridge-window-lifetime', daemon=True).start()

    def main_closing(self):
        if self.exiting.is_set():
            return True
        if self.tray is None:
            self.panel.window_error = 'Трей недоступен: окно оставлено открытым.'
            return False
        # FormClosing is waiting for this callback; Hide must not Invoke back
        # into its blocked UI thread until this handler has returned.
        self.defer(self.main.hide)
        return False

    def show_main(self):
        from cli_dispatcher.window_behavior import on_ui
        def show():
            import win32gui, win32con
            from System.Windows.Forms import FormWindowState
            form = self.main.native
            if form.WindowState == FormWindowState.Minimized:
                form.Hide()
                form.WindowState = FormWindowState.Normal
            self.main._bridge_window_behavior.clamp_main()
            hwnd = int(form.Handle.ToInt64())
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, 0, 0, 0, 0,
                win32con.SWP_NOACTIVATE | win32con.SWP_NOSIZE | win32con.SWP_NOMOVE)
        on_ui(self.main, show)

    def request_exit(self):
        if not self.exiting.is_set() and self.may_exit():
            self.finish_exit()

    def finish_exit(self):
        with self._exit_lock:
            if self.exiting.is_set():
                return
            self.exiting.set()
        self.panel.shutdown()
        self.dispose()
        self.main.destroy()

    def dispose(self):
        if self.tray is not None:
            self.tray.dispose()
            self.tray = None


class BridgeTray:
    """One NotifyIcon on the existing WinForms UI thread; no new process/loop."""
    def __init__(self, lifetime):
        from System.Drawing import SystemIcons
        from System.Windows.Forms import NotifyIcon, ContextMenuStrip, ToolStripMenuItem
        self.lifetime = lifetime
        self.icon = NotifyIcon()
        self.icon.Text = 'Bridge'
        self.icon.Icon = lifetime.main.native.Icon or SystemIcons.Application
        self.menu = ContextMenuStrip()
        self.items = {}
        for title, action in (
                ('Показать Bridge', lifetime.show_main),
                ('Автопередача', lifetime.panel.open),
                ('Выход', lifetime.request_exit)):
            item = ToolStripMenuItem(title)
            item.Click += lambda _s, _e, fn=action: lifetime.defer(fn)
            self.menu.Items.Add(item)
            self.items[title] = item
        self.icon.ContextMenuStrip = self.menu
        self.icon.DoubleClick += lambda *_: lifetime.defer(lifetime.show_main)
        self.icon.Visible = True

    def dispose(self):
        from cli_dispatcher.window_behavior import on_ui
        def close():
            self.icon.Visible = False
            self.icon.Dispose()
            self.menu.Dispose()
        form = self.lifetime.main.native
        if form is not None and not form.IsDisposed:
            on_ui(self.lifetime.main, close)
        else:
            close()
