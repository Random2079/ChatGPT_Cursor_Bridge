"""Window geometry and hidden edge recall. No transport/observer ownership here."""
from __future__ import annotations
import threading
import time
from contextlib import contextmanager

SNAP_DISTANCE_DIP = 24
EDGE_REVEAL_DIP = 2
HANDLE_MARGIN_DIP = 12
HANDLE_HIDE_DELAY_SECONDS = 0.6
PANEL_HIDE_DELAY_SECONDS = 1.0


@contextmanager
def pixels():
    import ctypes
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
    user.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
    old=user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    try:yield
    finally:
        if old:user.SetThreadDpiAwarenessContext(old)


def monitor(point=None,hwnd=None):
    import win32api
    handle=win32api.MonitorFromPoint(point,2) if point is not None else win32api.MonitorFromWindow(hwnd,2)
    return win32api.GetMonitorInfo(handle)


def cursor_pos(fallback=None):
    """Pointer for edge-tab / auto-hide only. Never required for CDP / gpt_return.

    Windows can return Access Denied (5) under UIPI, locked input desktop, or when
    another elevated surface owns the cursor. Fail soft: skip mouse-driven UI.
    """
    try:
        import win32api
        return win32api.GetCursorPos()
    except Exception:
        return fallback


def _is_cursor_pos_error(exc) -> bool:
    text = str(exc or '')
    if 'GetCursorPos' in text:
        return True
    args = getattr(exc, 'args', ())
    return bool(args) and args[0] == 5 and len(args) > 1 and args[1] == 'GetCursorPos'


def fit_rect(rect, area):
    x,y,w,h=rect;left,top,right,bottom=area
    w=max(1,min(w,right-left));h=max(1,min(h,bottom-top))
    return max(left,min(x,right-w)),max(top,min(y,bottom-h)),w,h


def on_ui(window, action):
    from System import Action
    form=window.native
    def physical():
        with pixels():action()
    if form.InvokeRequired:form.Invoke(Action(physical))
    else:physical()


def dock_rect(area,position,side,scale,collapsed=False,size=None,*,expanded=False):
    from cli_dispatcher.mini_geometry import parse_size
    x,y=position or (area[0],area[1])
    dip_w,dip_h=parse_size(size, expanded=expanded and not collapsed)
    w,h=int(dip_w*scale),int(dip_h*scale)
    if side=='top':y=area[1]
    elif side=='left':x=area[0]
    elif side=='right':x=area[2]-w
    x,y,w,h=fit_rect((x,y,w,h),area)
    if collapsed:
        tw,th=(int(120*scale),int(28*scale)) if side=='top' else (int(28*scale),int(100*scale))
        if side=='top':x,y=x+(w-tw)//2,area[1]
        else:x,y=(area[0] if side=='left' else area[2]-tw),y+(h-th)//2
        return fit_rect((x,y,tw,th),area)
    return x,y,w,h


def nearest_side(rect,area):
    x,y,w,h=rect
    distances={'top':abs(y-area[1]),'left':abs(x-area[0]),'right':abs(x+w-area[2])}
    return min(distances,key=distances.get)


def snapped_side(rect,area,threshold):
    # Compatibility for existing geometry tests/tools. The console itself now
    # always docks; a free placement is no longer an owner-facing mode.
    side=nearest_side(rect,area)
    x,y,w,h=rect
    distance={'top':abs(y-area[1]),'left':abs(x-area[0]),'right':abs(x+w-area[2])}[side]
    return side if distance<=threshold else None


def at_edge(point,bounds,side):
    x,y=point;l,t,r,b=bounds
    return l<=x<r and t<=y<b and (
        y<=t+1 if side=='top' else x<=l+1 if side=='left' else x>=r-2)


def handle_zone(point,bounds,area,position,side,scale,*,approach=False):
    """Only the saved handle's span, plus a corridor from the physical edge."""
    x,y=point;l,t,r,b=bounds
    if not (l<=x<r and t<=y<b):return False
    if approach:
        strip=max(1,int(EDGE_REVEAL_DIP*scale))
        return y<=t+strip if side=='top' else x<=l+strip if side=='left' else x>=r-strip
    hx,hy,hw,hh=dock_rect(area,position,side,scale,True)
    margin=int(HANDLE_MARGIN_DIP*scale)
    strip=max(1,int(EDGE_REVEAL_DIP*scale))
    if side=='top':
        return hx-margin<=x<=hx+hw+margin and y<=(t+strip if approach else hy+hh+margin)
    if side=='left':
        return hy-margin<=y<=hy+hh+margin and x<=(l+strip if approach else hx+hw+margin)
    return hy-margin<=y<=hy+hh+margin and x>=(r-strip if approach else hx-margin)


def capture_position(window):
    result=[]
    def read():
        import win32gui
        hwnd=int(window.native.Handle.ToInt64());r=win32gui.GetWindowRect(hwnd)
        result.append(((r[0],r[1],r[2]-r[0],r[3]-r[1]),monitor(hwnd=hwnd)['Work'],window.native._scale))
    on_ui(window,read)
    return result[0]


def place(window, *, position=None, tab_at=None, side=None, collapsed=False, attention=False, raise_window=True,
          handle_point=None, size=None, expanded=False, show=True):
    def apply():
        import win32gui,win32con
        from cli_dispatcher.mini_native import allow_mouse_activation, independent
        form=window.native;hwnd=int(form.Handle.ToInt64())
        if win32gui.IsIconic(hwnd):
            if not show:return
            from System.Windows.Forms import FormWindowState
            form.Hide();form.WindowState=FormWindowState.Normal
        if show:independent(window)
        scale=form._scale
        current=win32gui.GetWindowRect(hwnd)
        pos=position or tab_at or current[:2]
        area=monitor(point=tab_at or pos)['Work']
        if position is None and tab_at is not None:
            pos=(tab_at[0]-int(165*scale),tab_at[1]) if side in (None,'top') else (tab_at[0],tab_at[1]-int(210*scale))
        effective_side=side or ('top' if tab_at is not None else None)
        is_tab=collapsed or tab_at is not None
        rect=dock_rect(area,pos,effective_side,scale,is_tab,size=None if is_tab else size,expanded=expanded)
        if is_tab and handle_point is not None:
            x,y,w,h=rect
            x=handle_point[0]-w//2 if effective_side=='top' else x
            y=handle_point[1]-h//2 if effective_side!='top' else y
            rect=fit_rect((x,y,w,h),area)
        from System.Drawing import Size
        form.MinimumSize=Size(1,1)
        if not show:
            win32gui.SetWindowPos(hwnd,0,*rect,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER)
            return
        order=win32con.HWND_TOPMOST if is_tab and attention else win32con.HWND_NOTOPMOST
        if is_tab or not win32gui.IsWindowVisible(hwnd):
            allow_mouse_activation(window, False)
        win32gui.SetWindowPos(hwnd,order,*rect,win32con.SWP_NOACTIVATE)
        win32gui.ShowWindow(hwnd,win32con.SW_SHOWNOACTIVATE)
        if not is_tab:
            allow_mouse_activation(window, True)
        if not is_tab and raise_window:
            win32gui.SetWindowPos(hwnd,win32con.HWND_TOP,0,0,0,0,
                win32con.SWP_NOACTIVATE|win32con.SWP_NOMOVE|win32con.SWP_NOSIZE)
    on_ui(window,apply)


def drag(window):
    def apply():
        import win32gui,win32con
        from System.Windows.Forms import Control
        if not int(Control.MouseButtons):return
        win32gui.ReleaseCapture()
        win32gui.SendMessage(int(window.native.Handle.ToInt64()),win32con.WM_NCLBUTTONDOWN,win32con.HTCAPTION,0)
    on_ui(window,apply)


class WindowBehavior:
    """UI-thread timer survives main minimize. It never expands the console."""
    def __init__(self, main, host):
        from System.Windows.Forms import Timer
        self.main,self.host=main,host;self.pending=False;self.tab=False;self.leave_since=None
        self.timer=Timer();self.timer.Interval=200;self.timer.Tick+=self.tick
        self.clamp_main();self.timer.Start()
        main.native.FormClosed+=lambda *_:self.timer.Stop()

    def clamp_main(self):
        with pixels():self._clamp_main()

    def _clamp_main(self):
        import win32gui,win32con
        from System.Drawing import Size
        from System.Windows.Forms import FormWindowState,Control
        form=self.main.native;hwnd=int(form.Handle.ToInt64())
        if form.WindowState!=FormWindowState.Normal or int(Control.MouseButtons):return
        area=monitor(hwnd=hwnd)['Work'];scale=form._scale
        form.MinimumSize=Size(min(int(600*scale),area[2]-area[0]),min(int(450*scale),area[3]-area[1]))
        r=win32gui.GetWindowRect(hwnd);rect=(r[0],r[1],r[2]-r[0],r[3]-r[1])
        fixed=fit_rect(rect,area)
        if fixed!=rect:win32gui.SetWindowPos(hwnd,0,*fixed,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER)

    def dispatch(self, fn):
        if self.pending:return
        self.pending=True
        def run():
            try:fn()
            except Exception as exc:self.host.window_error=str(exc)
            finally:self.pending=False
        threading.Thread(target=run,name='bridge-window-action',daemon=True).start()

    def tick(self,*_):
        try:
            with pixels():self._tick()
        except Exception as exc:
            # Pointer Access Denied is UI-only; never latch it as a transport fault.
            if _is_cursor_pos_error(exc):
                if _is_cursor_pos_error(getattr(self.host,'window_error','')):
                    self.host.window_error=''
                return
            self.host.window_error=str(exc)

    def _tick(self):
        from System.Windows.Forms import Control
        import win32gui,win32con
        self._clamp_main()
        host=self.host
        if host.closed.is_set():self.timer.Stop();return
        point=cursor_pos()
        mini=host.window
        revision=getattr(host,'view_revision',0)
        if revision!=getattr(self,'view_revision',None):
            self.view_revision=revision
            self.tab=False;self.leave_since=None
            self.panel_entered=getattr(host,'from_handle',False);self.panel_leave_since=None
        if not host.collapsed:
            self.tab=False;self.leave_since=None
            if getattr(host,'dragging',False):return
            if mini and getattr(mini,'native',None) is not None and win32gui.IsWindowVisible(int(mini.native.Handle.ToInt64())) and not win32gui.IsIconic(int(mini.native.Handle.ToInt64())):
                hwnd=int(mini.native.Handle.ToInt64());area=monitor(hwnd=hwnd)['Work']
                if not int(Control.MouseButtons):
                    r=win32gui.GetWindowRect(hwnd);rect=(r[0],r[1],r[2]-r[0],r[3]-r[1])
                    expanded=getattr(host,'expanded',False)
                    anchor=(host.position or rect[:2]) if expanded else rect[:2]
                    fixed=dock_rect(area,anchor,host.side,mini.native._scale,size=getattr(host,'size',None),expanded=expanded) if getattr(host,'docked',False) else fit_rect(rect,area)
                    if rect!=fixed:win32gui.SetWindowPos(hwnd,0,*fixed,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER)
                    if not expanded:host.remember_position(fixed[0],fixed[1])
                    # No pointer → keep dock clamp, skip hover auto-hide (CDP unaffected).
                    if point is None:
                        if _is_cursor_pos_error(getattr(host,'window_error','')):
                            host.window_error=''
                        return
                    x,y,w,h=fixed
                    if x<=point[0]<x+w and y<=point[1]<y+h:
                        self.panel_entered=True;self.panel_leave_since=None
                    elif getattr(host,'docked',False) and self.panel_entered:
                        if self.panel_leave_since is None:self.panel_leave_since=time.monotonic()
                        elif time.monotonic()-self.panel_leave_since>=PANEL_HIDE_DELAY_SECONDS:
                            self.panel_leave_since=None
                            self.dispatch(lambda:host.auto_hide(revision))
            return
        # Collapsed edge tab needs a real pointer. Without it, do nothing quietly.
        if point is None:
            if _is_cursor_pos_error(getattr(host,'window_error','')):
                host.window_error=''
            return
        if _is_cursor_pos_error(getattr(host,'window_error','')):
            host.window_error=''
        native=getattr(mini,'native',None)
        scale=native._scale if native is not None else self.main.native._scale
        saved=monitor(point=host.position or point)
        area,bounds=saved['Work'],saved['Monitor']
        # Before the first placement, use a stable centre rather than following
        # every cursor coordinate and offering the whole edge as a hot zone.
        from cli_dispatcher.mini_geometry import BASE_HEIGHT, BASE_WIDTH
        position=host.position or (area[0]+max(0,area[2]-area[0]-int(BASE_WIDTH*scale))//2,
                                   area[1]+max(0,area[3]-area[1]-int(BASE_HEIGHT*scale))//2)
        edge=handle_zone(point,bounds,area,position,host.side,scale,approach=True)
        if edge:
            self.leave_since=None
            if not self.tab and not self.pending:
                self.tab=True;self.dispatch(lambda:host.show_tab(attention=True,anchor=position,expected_revision=revision,handle_point=point))
        elif self.tab and not self.pending and mini and getattr(mini,'native',None) is not None:
            r=win32gui.GetWindowRect(int(mini.native.Handle.ToInt64()))
            margin=int(HANDLE_MARGIN_DIP*scale)
            near_handle=r[0]-margin<=point[0]<=r[2]+margin and r[1]-margin<=point[1]<=r[3]+margin
            if near_handle or edge:
                self.leave_since=None
            elif self.leave_since is None:self.leave_since=time.monotonic()
            elif time.monotonic()-self.leave_since>=HANDLE_HIDE_DELAY_SECONDS:
                self.tab=False;self.leave_since=None;self.dispatch(host.release_tab)
