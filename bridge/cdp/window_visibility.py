"""Win32 visibility of the verified Bridge-profile browser only. No headless."""
from pathlib import Path
from bridge.cdp.launch import CHROME_PORT, BRIDGE_CHROME_PROFILE


def bridge_hwnds(port=CHROME_PORT, profile=BRIDGE_CHROME_PROFILE):
    import win32gui, win32process
    from bridge.cdp.launch import list_bridge_chrome_processes
    processes=list_bridge_chrome_processes(port,Path(profile))
    pids={int(p['pid']) for p in processes}
    if not pids:raise RuntimeError('Не подтверждён процесс Chrome с точным Bridge-профилем и CDP-портом')
    handles=[]
    def collect(hwnd,_):
        if win32process.GetWindowThreadProcessId(hwnd)[1] in pids and win32gui.GetClassName(hwnd)=='Chrome_WidgetWin_1':
            handles.append(hwnd)
    win32gui.EnumWindows(collect,None)
    return handles


def native_visibility(handles, show):
    import win32gui
    for hwnd in handles:
        if win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd,7 if show else 0)  # SW_SHOWMINNOACTIVE / SW_HIDE
    if not show and any(win32gui.IsWindowVisible(h) for h in handles):
        raise RuntimeError('Win32 не подтвердил скрытие всех окон Bridge Chrome')


class BridgeChromeVisibility:
    def __init__(self,port=CHROME_PORT,profile=BRIDGE_CHROME_PROFILE):
        self.port,self.profile=port,profile
        self.user_visible=False;self.disabled=False;self.verified=None
        self.status=dict(status='unverified',error='')

    def ensure_hidden(self,pin,target,probe):
        if self.user_visible or self.disabled:return dict(self.status)
        if self.verified==(pin,target):return dict(self.status)
        handles=[]
        try:
            before=probe()
            if not before.get('ok') or before.get('pin')!=pin:
                raise RuntimeError('Main не прочитан до скрытия')
            handles=bridge_hwnds(self.port,self.profile)
            if not handles:
                raise RuntimeError('Не найдено проверенное окно Bridge Chrome для скрытия')
            native_visibility(handles,False)
            after=probe()
            if not after.get('ok') or after.get('pin')!=pin:
                raise RuntimeError('Main не прочитан после SW_HIDE')
            self.verified=(pin,target)
            self.status=dict(status='hidden',error='',windows=len(handles),pin=pin,target=target)
        except Exception as exc:
            # Bounded safe fallback, never repeat a failed hide automatically.
            try:native_visibility(handles,True)
            except Exception:pass
            self.disabled=True
            self.status=dict(status='fallback',error=str(exc),windows=len(handles))
        return dict(self.status)

    def show(self):
        handles=bridge_hwnds(self.port,self.profile)
        native_visibility(handles,True)
        # Existing explicit CDP action restores normal bounds after native Show.
        from bridge.cdp.launch import show_bridge_chrome_windows
        result=show_bridge_chrome_windows(self.port)
        if not result.get('ok'):raise RuntimeError(result.get('error') or 'Chrome не удалось показать')
        self.user_visible=True
        self.status=dict(status='visible',error='',windows=len(handles))
        return dict(self.status)

    def allow_background(self):
        self.user_visible=False;self.disabled=False;self.verified=None
