"""Operations on Bridge's own WinForms/WebView2 form only."""


def independent(window):
    form=window.native
    if form is None:return
    # Called on the WinForms UI thread, before loading the local React view.
    form.Owner=None
    form.TopLevel=True
    # Do not set WinForms.ShowInTaskbar here: it recreates an HWND while the
    # asynchronous WebView2 controller is initializing (E_ABORT). Native tool
    # styles suppress the shell button without replacing the controller HWND.
    import ctypes
    from ctypes import wintypes
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.GetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int];user.GetWindowLongW.restype=ctypes.c_long
    user.SetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int,ctypes.c_long]
    hwnd=int(form.Handle.ToInt64())
    user.SetWindowLongW(hwnd,-20,(user.GetWindowLongW(hwnd,-20)|0x80)&~0x40000)
    # A separate taskbar identity avoids group-minimizing both Bridge windows.
    from win32com.propsys import propsys, pscon
    store=propsys.SHGetPropertyStoreForWindow(int(form.Handle.ToInt64()),propsys.IID_IPropertyStore)
    store.SetValue(pscon.PKEY_AppUserModel_ID,propsys.PROPVARIANTType('Yan.DS.BridgeMain.TransferMini'))
    store.Commit()


def set_topmost(window, enabled):
    from System import Action
    def apply():
        import ctypes
        from ctypes import wintypes
        form=window.native
        form.Owner=None
        window.on_top=enabled
        user=ctypes.WinDLL('user32',use_last_error=True)
        user.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
        user.SetWindowPos.restype=wintypes.BOOL
        if not user.SetWindowPos(int(form.Handle.ToInt64()),-1 if enabled else -2,0,0,0,0,0x0010|0x0001|0x0002):
            raise ctypes.WinError(ctypes.get_last_error())
    form=window.native
    if form.InvokeRequired:form.Invoke(Action(apply))
    else:apply()


def allow_mouse_activation(window, enabled):
    """Set how Windows handles the next real click without activating the window."""
    import win32gui, win32con

    hwnd = int(window.native.Handle.ToInt64())
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    window.focus = enabled
    requested = style & ~win32con.WS_EX_NOACTIVATE if enabled else style | win32con.WS_EX_NOACTIVATE
    if style != requested:
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, requested)


def focus_own_webview(form):
    """Keyboard goes to this window's page, so a selection copies with Ctrl+C."""
    control=getattr(getattr(form,'browser',None),'webview',None)
    if control is None:
        return False
    control.Focus()
    return True


def activate_from_pointer(window):
    """Only an explicit pointer event enables keyboard input; never a timer."""
    from System import Action
    def apply():
        import ctypes
        from ctypes import wintypes
        form=window.native
        window.focus=True
        hwnd=int(form.Handle.ToInt64())
        user=ctypes.WinDLL('user32',use_last_error=True)
        user.GetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int]
        user.GetWindowLongW.restype=ctypes.c_long
        user.SetWindowLongW.argtypes=[wintypes.HWND,ctypes.c_int,ctypes.c_long]
        user.SetWindowLongW.restype=ctypes.c_long
        style=user.GetWindowLongW(hwnd,-20)
        user.SetWindowLongW(hwnd,-20,style & ~0x08000000)
        form.Activate()
        focus_own_webview(form)
    form=window.native
    if form.InvokeRequired:form.Invoke(Action(apply))
    else:apply()


def dock(window, side, collapsed):
    """Dock this tool HWND inside the current monitor work area, no activation."""
    from System import Action
    from System.Windows.Forms import Screen
    def apply():
        import ctypes
        from ctypes import wintypes
        form=window.native;area=Screen.FromHandle(form.Handle).WorkingArea
        user=ctypes.WinDLL('user32',use_last_error=True)
        scale=user.GetDpiForWindow(int(form.Handle.ToInt64()))/96
        from cli_dispatcher.mini_geometry import BASE_HEIGHT, BASE_WIDTH
        width=int((26 if collapsed else BASE_WIDTH)*scale)
        height=min(int((100 if collapsed else BASE_HEIGHT)*scale),area.Height)
        x=area.Left if side=='left' else area.Right-width
        y=area.Top+(area.Height-height)//2
        user.SetWindowPos.argtypes=[wintypes.HWND,wintypes.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,wintypes.UINT]
        user.SetWindowPos.restype=wintypes.BOOL
        if not user.SetWindowPos(int(form.Handle.ToInt64()),0,x,y,width,height,0x0010|0x0004):
            raise ctypes.WinError(ctypes.get_last_error())
    form=window.native
    if form.InvokeRequired:form.Invoke(Action(apply))
    else:apply()
