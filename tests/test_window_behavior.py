import pytest
from cli_dispatcher.window_behavior import fit_rect

@pytest.mark.parametrize('rect,area,expected',[
 ((-1000,2000,1375,975),(0,0,1920,1040),(0,65,1375,975)),
 ((1900,100,1100,780),(0,0,1280,720),(180,0,1100,720)),
 ((-1800,90,700,500),(-1920,0,0,1040),(-1800,90,700,500)),
 ((6000,0,2200,1400),(0,40,1024,768),(0,40,1024,728)),
 ((30,60,800,600),(0,0,1920,1040),(30,60,800,600)),
])
def test_fit_real_pixel_rect_for_dpi_missing_monitor_and_resize(rect,area,expected):
 assert fit_rect(rect,area)==expected


def test_production_edge_timer_never_expands_and_hides_tab_on_leave(monkeypatch):
 import sys,threading
 from types import SimpleNamespace
 import win32api,win32gui
 from cli_dispatcher.window_behavior import WindowBehavior
 import cli_dispatcher.window_behavior as module
 monkeypatch.setitem(sys.modules,'System.Windows.Forms',SimpleNamespace(Control=SimpleNamespace(MouseButtons=0)))
 point=[(500,0)];events=[];visible=[False]
 monkeypatch.setattr(win32api,'GetCursorPos',lambda:point[0])
 monkeypatch.setattr(module,'monitor',lambda **kw:{'Monitor':(0,0,1920,1080),'Work':(0,0,1920,1040)})
 monkeypatch.setattr(win32gui,'GetWindowRect',lambda _: (425,0,575,35))
 monkeypatch.setattr(win32gui,'IsWindowVisible',lambda _:visible[0])
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:False)
 def show_tab(*args, **kwargs):
  visible[0]=True
  events.append(('tab',args))
 def release_tab():
  visible[0]=False
  events.append(('hide',))
 host=SimpleNamespace(closed=threading.Event(),collapsed=True,side='top',position=(335,0),
  window=SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda:17),_scale=1)),
  show_tab=show_tab,release_tab=release_tab)
 policy=WindowBehavior.__new__(WindowBehavior);policy.host=host;policy.pending=False;policy.leave_since=None
 clock=[0.];monkeypatch.setattr(module.time,'monotonic',lambda:clock[0])
 policy._clamp_main=lambda:None;policy.dispatch=lambda fn:fn()
 policy._tick();assert events==[('tab',())] and host.collapsed
 policy._tick();assert len(events)==1
 point[0]=(500,20);policy._tick();assert len(events)==1  # Entering tab is not leaving it.
 point[0]=(800,150);policy._tick();assert events[-1]==('tab',())
 clock[0]=.7;policy._tick();assert events[-1]==('hide',) and host.collapsed
 point[0]=(500,0);policy._tick();assert events[-1]==('tab',())


@pytest.mark.parametrize('minimized',[False,True])
@pytest.mark.parametrize('collapsed',[False,True])
def test_place_shows_panel_or_edge_tab_without_focus(monkeypatch,minimized,collapsed):
 import sys
 from types import SimpleNamespace
 import win32gui,win32con
 import cli_dispatcher.window_behavior as module
 events=[]
 form=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda:17),_scale=1.25,
     Hide=lambda:events.append('hide'),WindowState='minimized' if minimized else 'normal')
 monkeypatch.setitem(sys.modules,'System.Drawing',SimpleNamespace(Size=lambda *a:a))
 monkeypatch.setitem(sys.modules,'System.Windows.Forms',SimpleNamespace(FormWindowState=SimpleNamespace(Normal='normal')))
 monkeypatch.setattr(module,'on_ui',lambda window,fn:fn())
 monkeypatch.setattr('cli_dispatcher.mini_native.independent',lambda window:events.append(('independent',form.WindowState)))
 monkeypatch.setattr('cli_dispatcher.mini_native.allow_mouse_activation',lambda _,enabled:events.append(('activation',enabled)))
 monkeypatch.setattr(module,'monitor',lambda **kw:{'Work':(0,0,1920,1040)})
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:minimized)
 monkeypatch.setattr(win32gui,'GetWindowRect',lambda _:(224,224,374,259))
 monkeypatch.setattr(win32gui,'SetWindowPos',lambda hwnd,order,x,y,w,h,flags:events.append(('position',order,flags)))
 def show(hwnd,cmd):
  assert form.WindowState=='normal'
  events.append(('show',cmd))
 monkeypatch.setattr(win32gui,'ShowWindow',show)
 module.place(SimpleNamespace(native=form),position=(224,224),collapsed=collapsed,attention=collapsed)
 if minimized:assert events[0]=='hide'
 assert ('show',win32con.SW_SHOWNOACTIVATE) in events
 if collapsed:
  assert events[-3:]==[('activation',False),('position',win32con.HWND_TOPMOST,win32con.SWP_NOACTIVATE),
                      ('show',win32con.SW_SHOWNOACTIVATE)]
 else:
  assert events[-1]==('position',win32con.HWND_TOP,
      win32con.SWP_NOACTIVATE|win32con.SWP_NOMOVE|win32con.SWP_NOSIZE)
 assert all(e[2]&win32con.SWP_NOACTIVATE for e in events if isinstance(e,tuple) and e[0]=='position')
 events.clear()
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:False)
 module.place(SimpleNamespace(native=form),position=(224,224),expanded=True,show=False)
 assert events==[('position',0,win32con.SWP_NOACTIVATE|win32con.SWP_NOZORDER)]


@pytest.mark.parametrize('side',["top","left","right"])
@pytest.mark.parametrize('scale',[1,1.25,1.5,2])
def test_three_dock_edges_are_inside_monitor_and_expand_toward_center(side,scale):
 from cli_dispatcher.window_behavior import dock_rect
 area=(-1920,40,0,1080);pos=(-1500,200)
 panel=dock_rect(area,pos,side,scale)
 tab=dock_rect(area,pos,side,scale,True)
 for x,y,w,h in (panel,tab):
  assert area[0]<=x and area[1]<=y and x+w<=area[2] and y+h<=area[3]
 if side=='top':assert panel[1]==tab[1]==area[1]
 if side=='left':assert panel[0]==tab[0]==area[0]
 if side=='right':assert panel[0]+panel[2]==tab[0]+tab[2]==area[2]
 assert tab==dock_rect(area,pos,side,scale,True)


def test_snap_threshold_and_floating_placement_do_not_guess_side():
 from cli_dispatcher.window_behavior import snapped_side,at_edge
 area=(0,0,1920,1040)
 assert snapped_side((5,400,330,420),area,24)=='left'
 assert snapped_side((1580,300,330,420),area,24)=='right'
 assert snapped_side((700,4,330,420),area,24)=='top'
 assert snapped_side((700,300,330,420),area,24) is None
 assert at_edge((1919,500),(0,0,1920,1080),'right')
 assert not at_edge((700,0),(0,0,1920,1080),'left')


@pytest.mark.parametrize('side',['top','left','right'])
@pytest.mark.parametrize('scale',[1,1.25,1.5,2])
def test_entire_selected_edge_reveals_handle_without_searching_saved_offset(side,scale):
 from cli_dispatcher.window_behavior import dock_rect,handle_zone
 bounds=(-1920,0,0,1080);area=(-1920,40,0,1080);pos=(-1500,200)
 x,y,w,h=dock_rect(area,pos,side,scale,True)
 hit=(x+w//2,bounds[1]) if side=='top' else (bounds[0],y+h//2) if side=='left' else (bounds[2]-1,y+h//2)
 assert handle_zone(hit,bounds,area,pos,side,scale,approach=True)
 assert handle_zone((x+w//2,y+h//2),bounds,area,pos,side,scale)
 far=(bounds[2]-1,0) if side=='top' else (hit[0],bounds[3]-1)
 assert handle_zone(far,bounds,area,pos,side,scale,approach=True)
 assert not handle_zone((1000,100),bounds,area,pos,side,scale,approach=True)


def test_snap_distance_is_named_and_scales_in_existing_drag_contract():
 from cli_dispatcher.window_behavior import SNAP_DISTANCE_DIP,HANDLE_HIDE_DELAY_SECONDS
 assert SNAP_DISTANCE_DIP==24 and .3<=HANDLE_HIDE_DELAY_SECONDS<=1


@pytest.mark.parametrize('docked',[False,True])
@pytest.mark.parametrize('from_handle',[False,True])
def test_open_docked_panel_hides_after_real_leave_delay_floating_stays(monkeypatch,docked,from_handle):
 import sys,threading
 from types import SimpleNamespace
 import win32gui,win32api
 import cli_dispatcher.window_behavior as module
 from cli_dispatcher.window_behavior import WindowBehavior,PANEL_HIDE_DELAY_SECONDS
 monkeypatch.setitem(sys.modules,'System.Windows.Forms',SimpleNamespace(Control=SimpleNamespace(MouseButtons=0)))
 point=[(100,200)];clock=[0.];calls=[]
 monkeypatch.setattr(win32api,'GetCursorPos',lambda:point[0])
 monkeypatch.setattr(win32gui,'IsWindowVisible',lambda _:True)
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:False)
 monkeypatch.setattr(win32gui,'GetWindowRect',lambda _:(0,100,330,520))
 monkeypatch.setattr(module,'monitor',lambda **kw:{'Monitor':(0,0,1920,1080),'Work':(0,0,1920,1040)})
 monkeypatch.setattr(module.time,'monotonic',lambda:clock[0])
 host=SimpleNamespace(closed=threading.Event(),collapsed=False,docked=docked,side='left',view_revision=7,
  dragging=False,from_handle=from_handle,size=(330,420),remember_position=lambda *p:None,auto_hide=lambda rev:calls.append(rev),
  window=SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda:17),_scale=1)))
 policy=WindowBehavior.__new__(WindowBehavior);policy.host=host;policy.pending=False
 policy._clamp_main=lambda:None;policy.dispatch=lambda fn:fn()
 if from_handle:point[0]=(900,900)  # Cursor left before the first timer tick.
 policy._tick();point[0]=(900,900);policy._tick()
 clock[0]=PANEL_HIDE_DELAY_SECONDS-.1;policy._tick();assert calls==[]
 clock[0]=PANEL_HIDE_DELAY_SECONDS+.1;policy._tick()
 assert calls==([7] if docked else [])


def test_pointer_activation_focuses_this_windows_page():
 from types import SimpleNamespace
 from cli_dispatcher.mini_native import focus_own_webview
 focused=[]
 form=SimpleNamespace(browser=SimpleNamespace(webview=SimpleNamespace(Focus=lambda:focused.append(True))))
 assert focus_own_webview(form) is True and focused==[True]
 assert focus_own_webview(SimpleNamespace()) is False


def test_full_panel_is_click_activatable_and_edge_tab_is_passive(monkeypatch):
 from types import SimpleNamespace
 import win32gui,win32con
 from cli_dispatcher.mini_native import allow_mouse_activation
 passive=win32con.WS_EX_NOACTIVATE
 style=[passive|win32con.WS_EX_TOOLWINDOW]
 monkeypatch.setattr(win32gui,'GetWindowLong',lambda *_:style[0])
 monkeypatch.setattr(win32gui,'SetWindowLong',lambda _,__,requested:style.__setitem__(0,requested))
 window=SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda:17)),focus=False)
 allow_mouse_activation(window,True)
 assert window.focus and style[0]==win32con.WS_EX_TOOLWINDOW
 allow_mouse_activation(window,False)
 assert not window.focus and style[0]==passive|win32con.WS_EX_TOOLWINDOW


def test_getcursorpos_access_denied_is_ui_only_and_clears_window_error(monkeypatch):
 """Access Denied on GetCursorPos must not latch mini_window_error or raise.

 CDP / gpt_return poll on a different thread; the edge timer only drives mouse UI.
 """
 import sys,threading
 from types import SimpleNamespace
 import pywintypes,win32api,win32gui
 import cli_dispatcher.window_behavior as module
 from cli_dispatcher.window_behavior import WindowBehavior,cursor_pos,_is_cursor_pos_error

 def boom():
  raise pywintypes.error(5,'GetCursorPos','Отказано в доступе.')

 monkeypatch.setattr(win32api,'GetCursorPos',boom)
 assert cursor_pos() is None
 assert cursor_pos(fallback=(1,2))==(1,2)
 assert _is_cursor_pos_error(pywintypes.error(5,'GetCursorPos','Отказано в доступе.'))
 assert _is_cursor_pos_error("(5, 'GetCursorPos', 'Отказано в доступе.')")

 monkeypatch.setitem(sys.modules,'System.Windows.Forms',SimpleNamespace(Control=SimpleNamespace(MouseButtons=0)))
 monkeypatch.setattr(win32gui,'IsWindowVisible',lambda _:True)
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:False)
 monkeypatch.setattr(win32gui,'GetWindowRect',lambda _:(0,100,330,520))
 monkeypatch.setattr(win32gui,'SetWindowPos',lambda *a:None)
 monkeypatch.setattr(module,'monitor',lambda **kw:{'Monitor':(0,0,1920,1080),'Work':(0,0,1920,1040)})
 host=SimpleNamespace(closed=threading.Event(),collapsed=False,docked=True,side='left',view_revision=1,
  dragging=False,from_handle=False,window_error="(5, 'GetCursorPos', 'Отказано в доступе.')",
  remember_position=lambda *p:None,auto_hide=lambda rev:None,
  window=SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda:17),_scale=1)))
 policy=WindowBehavior.__new__(WindowBehavior);policy.host=host;policy.pending=False
 policy._clamp_main=lambda:None;policy.dispatch=lambda fn:fn()
 policy.tick()  # must not raise; must clear the GetCursorPos latch
 assert host.window_error==''
 # Collapsed path also soft-fails without revealing a tab.
 host.collapsed=True;host.window_error="(5, 'GetCursorPos', 'Отказано в доступе.')"
 host.position=(100,0);host.side='top';host.show_tab=lambda *a,**k:(_ for _ in ()).throw(AssertionError('no tab'))
 host.release_tab=lambda:(_ for _ in ()).throw(AssertionError('no release'))
 policy.main=SimpleNamespace(native=SimpleNamespace(_scale=1))
 policy.leave_since=None;policy.pending=False
 policy.tick()
 assert host.window_error==''


def test_transfer_poll_extension_path_ignores_window_cursor_errors():
 """Regression: extension mini poll must not call GetCursorPos / depend on mouse."""
 import inspect
 from cli_dispatcher import transfer_window as tw
 src=inspect.getsource(tw.TransferWindowHost.poll_once)+inspect.getsource(tw.TransferWindowHost._publish_extension_mini)
 assert 'GetCursorPos' not in src
 assert 'cursor_pos' not in src


@pytest.mark.parametrize('disappearance',['first_show_failed','tab_hidden','tab_minimized','panel_minimized','panel_hidden'])
def test_edge_recall_recovers_from_native_visibility_loss(monkeypatch, disappearance):
 import sys
 from types import SimpleNamespace
 import win32gui
 import cli_dispatcher.window_behavior as module
 from cli_dispatcher.transfer_window import TransferWindowHost

 calls=[]
 native=SimpleNamespace(visible=False, iconic=False, _scale=1,
                        Handle=SimpleNamespace(ToInt64=lambda:17))
 form=SimpleNamespace(native=native,hide=lambda:setattr(native,'visible',False))
 host=TransferWindowHost(SimpleNamespace(),lambda:None)
 host.window=form
 host.side='right'
 host.position=(1590,100)
 panel_rect=(1590,100,330,680)
 tab_rect=(1892,300,28,100)
 point=[(1919,350)]
 rect=[None]
 monkeypatch.setitem(sys.modules,'System.Windows.Forms',SimpleNamespace(Control=SimpleNamespace(MouseButtons=0)))
 monkeypatch.setattr(module,'cursor_pos',lambda:point[0])
 monkeypatch.setattr(module,'monitor',lambda **kw:{'Monitor':(0,0,1920,1080),'Work':(0,0,1920,1040)})
 monkeypatch.setattr(win32gui,'IsWindowVisible',lambda _:native.visible)
 monkeypatch.setattr(win32gui,'IsIconic',lambda _:native.iconic)
 def get_rect(_):
  x,y,w,h=rect[0]
  return x,y,x+w,y+h
 monkeypatch.setattr(win32gui,'GetWindowRect',get_rect)
 monkeypatch.setattr(host,'start_polling',lambda:None)
 monkeypatch.setattr(host,'_remember_current',lambda:None)

 def place(window, *, collapsed=False, **kwargs):
  calls.append(collapsed)
  if disappearance=='first_show_failed' and collapsed and calls.count(True)==1:
   raise OSError('native show failed')
  rect[0]=tab_rect if collapsed else panel_rect
  native.visible=True
  native.iconic=False

 monkeypatch.setattr(module,'place',place)
 policy=module.WindowBehavior.__new__(module.WindowBehavior)
 policy.host=host
 policy.pending=False
 policy._clamp_main=lambda:None

 def dispatch(action):
  try:action()
  except OSError as exc:host.window_error=str(exc)
 policy.dispatch=dispatch

 host.open()
 if disappearance.startswith('panel_'):
  native.iconic=disappearance=='panel_minimized'
  native.visible=disappearance!='panel_hidden'
 else:
  host.auto_hide(host.view_revision)
  policy._tick()
  if disappearance=='tab_hidden':native.visible=False
  if disappearance=='tab_minimized':native.iconic=True
 policy._tick()
 policy._tick()
 assert host.collapsed and native.visible and not native.iconic and rect[0]==tab_rect
 assert host.position==(1590,100)
 show_attempts=1 if disappearance.startswith('panel_') else 2
 assert calls.count(True)==show_attempts
 policy._tick()
 assert calls.count(True)==show_attempts
