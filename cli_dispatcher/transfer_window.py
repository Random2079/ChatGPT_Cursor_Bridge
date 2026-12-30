"""One optional view and one polling owner over the existing DesktopService."""
from copy import deepcopy
from pathlib import Path
import inspect
import json
import threading
import time

# Status poll only. History recovery already uses this focus budget.
# The CDP default of 20s must not sit in front of the Cursor check.
_GPT_STATUS_TIMEOUT = 2.0


class TransferWindowHost:
    def __init__(self, service, create_window, interval=1.5, show_main=None, preferences=None, background_chrome=None):
        self.service, self.create_window = service, create_window
        self.interval = interval
        self.background_chrome=background_chrome
        self.lock = threading.RLock()
        self.poll_lock = threading.Lock()
        self.closed = threading.Event()
        self.window = self.worker = None
        self.show_main=show_main
        self.selector_request=0
        self.preferences=preferences
        self.topmost=False
        self.window_error=''
        self.dragging=False
        self.view_revision=0
        self.lifecycle=dict(created=0,loaded=0,opened=0,hidden=0)
        self.from_handle=False
        self.position=None;self.side='right';self.mode='hidden';self.docked=True;self.tab_point=None;self.tab_anchor=None;self.collapsed=True;self.chat_list={};self._chat_refresh=0.
        from cli_dispatcher.mini_geometry import BASE_HEIGHT, DEFAULT_SIZE, EXPANDED_SIZE, parse_size
        self.compact_size=DEFAULT_SIZE
        self.expanded_size=EXPANDED_SIZE
        self.expanded=False
        if preferences and preferences.is_file():
            try:
                prefs=json.loads(preferences.read_text(encoding='utf-8'))
                self.topmost=False
                pos=prefs.get('position')
                if isinstance(pos,list) and len(pos)==2 and all(type(v) is int and abs(v)<100000 for v in pos):self.position=tuple(pos)
                size=prefs.get('size')
                if isinstance(size,list) and len(size)==2 and all(type(v) is int for v in size):
                    self.compact_size=parse_size(size)
                    if prefs.get('layout_version') in (None, 1, 2):
                        self.compact_size=parse_size((self.compact_size[0], max(self.compact_size[1], BASE_HEIGHT)))
                self.expanded_size=parse_size(prefs.get('expanded_size'),expanded=True)
                self.side=prefs.get('side') if prefs.get('side') in ('top','left','right') else 'right'
                self.mode=prefs.get('mode') if prefs.get('mode') in ('hidden','tab','panel') else 'hidden'
                if self.mode=='tab':self.mode='hidden'  # Legacy persistent handle becomes edge-reveal.
                was_docked=prefs.get('docked') is True
                self.docked=True
                if prefs.get('layout_version') not in (2, 3) and not was_docked:
                    self.side='right';self.docked=True
                self.collapsed=self.mode!='panel'
            except (OSError,ValueError):pass
        self.data = dict(state='loading', mini_poll_error='', mini_controller_connected=False)

    def _window_event(self, event):
        # UI diagnostics only. Never write to the send journal or task state.
        self.lifecycle[event]=self.lifecycle.get(event,0)+1
        self.lifecycle['last_event']=event
        self.lifecycle['monotonic']=time.monotonic()
        try:
            import os
            self.service.events.append('', 'mini_window', event, source='view',
                                       pid=os.getpid(), revision=self.view_revision,
                                       mode=self.mode, side=self.side)
        except Exception:
            pass  # Diagnostics must not affect window/task lifecycle.

    def _view_loaded(self, *args):
        with self.lock:
            self._window_event('loaded')

    def _prepare(self):
        if self.closed.is_set():raise RuntimeError('Bridge закрывается')
        if self.window is None:
            self.window=self.create_window()
            self.window.events.closing+=self._hide_on_close
            self.window.events.loaded+=self._view_loaded
            self._window_event('created')
        self.start_polling()

    def start_polling(self):
        with self.lock:
            if self.worker is None and not self.closed.is_set():
                self.worker=threading.Thread(target=self._run,name='transfer-view-owner',daemon=True)
                self.worker.start()

    def open(self,from_handle=False):
        # Explicit click only; top-edge hover can reveal only the tab.
        with self.lock:
            self._prepare();self.from_handle=from_handle;self.view_revision+=1;self.collapsed=False;self.mode='panel';self._save_preferences()
            self._window_event('opened')
            if getattr(self.window,'native',None) is not None:
                from cli_dispatcher.window_behavior import place
                place(self.window,position=self.position or self.tab_anchor,side=self.side,size=self.size,expanded=self.expanded)
                self._remember_current()
            else:self.window.show()
        return dict(open=True)

    def show_tab(self,x=None,y=None,attention=False,anchor=None,expected_revision=None,handle_point=None):
        with self.lock:
            if expected_revision is not None and expected_revision!=self.view_revision:return
            if not self.collapsed:return
            self._prepare()
            if x is not None:self.tab_point=(x,y)
            if getattr(self.window,'native',None) is not None:
                from cli_dispatcher.window_behavior import place,capture_position
                if anchor is not None:self.tab_anchor=anchor
                if self.position is None and self.tab_anchor is None:
                    _,area,scale=capture_position(self.window)
                    from cli_dispatcher.mini_geometry import BASE_HEIGHT, BASE_WIDTH
                    self.tab_anchor=(area[0]+max(0,area[2]-area[0]-int(BASE_WIDTH*scale))//2,
                                     area[1]+max(0,area[3]-area[1]-int(BASE_HEIGHT*scale))//2)
                place(self.window,position=self.position or self.tab_anchor,side=self.side,collapsed=True,attention=attention,handle_point=handle_point)
        return dict(tab=True)

    def restore_view(self):
        if self.mode=='panel':return self.open()
        # Hidden state stays truly hidden; the window timer reveals only on hover.

    def release_tab(self):
        return self.hide_tab()

    def hide_tab(self):
        with self.lock:
            if self.collapsed and self.window:self.window.hide()

    def remember_position(self,x,y):
        position=(int(x),int(y))
        if position!=self.position:
            previous=self.position
            self.position=position
            try:self._save_preferences()
            except Exception:
                self.position=previous
                raise

    def begin_drag(self):
        if self.window and not self.collapsed:
            from cli_dispatcher.window_behavior import drag
            self.dragging=True
            try:
                drag(self.window)
                self._finish_drag()
            finally:self.dragging=False
        return dict(drag=True)

    def _finish_drag(self):
        from cli_dispatcher.window_behavior import capture_position,nearest_side,place
        rect,area,scale=capture_position(self.window)
        self.side=nearest_side(rect,area);self.docked=True
        place(self.window,position=rect[:2],side=self.side,size=self.size,expanded=self.expanded,raise_window=False)
        # Save the snapped native coordinates, not the arbitrary drop point.
        snapped,_,_=capture_position(self.window)
        self.position=snapped[:2]
        # Docking is a transition to the hidden edge console, not just moving
        # an ordinary expanded window to a new coordinate.
        self.hide()

    def _hide_on_close(self):
        if self.closed.is_set():
            return True
        # FormClosing waits for this handler: do not Invoke the UI thread here.
        threading.Thread(target=self.hide,name='hide-transfer-view',daemon=True).start()
        return False

    def _remember_current(self):
        if self.window is not None and getattr(self.window,'native',None) is not None and not self.collapsed and not self.expanded:
            from cli_dispatcher.window_behavior import capture_position
            rect,_,_=capture_position(self.window);self.remember_position(rect[0],rect[1])

    def hide(self, *, remember_position=True):
        with self.lock:
            if remember_position:self._remember_current()
            self.view_revision+=1;self.collapsed=True;self.mode='hidden';self._save_preferences()
            self._window_event('hidden')
            if self.window:self.window.hide()
        return dict(hidden=True)

    def collapse_unavailable_panel(self, expected_revision):
        import win32gui
        with self.lock:
            if self.view_revision!=expected_revision or self.collapsed or self.dragging:return
            native=getattr(self.window,'native',None)
            if native is None:return
            hwnd=int(native.Handle.ToInt64())
            # Recheck under the lock: an explicit open may have completed since the tick.
            if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):return
            return self.hide(remember_position=False)

    def auto_hide(self, expected_revision):
        with self.lock:
            if self.view_revision!=expected_revision or self.collapsed or not self.docked or self.dragging:return
            self._window_event('mouse_leave_autohide')
            return self.hide()

    def minimize(self):
        return self.set_collapsed(True)

    def set_collapsed(self, value):
        if not isinstance(value,bool):raise ValueError('Неверное состояние пульта')
        if not value:return self.open(from_handle=True)
        return self.hide()

    def set_side(self, side):
        if side not in ('top','left','right'):raise ValueError('Неизвестный край')
        with self.lock:
            self.side=side;self._save_preferences()
        return dict(side=side)

    def _save_preferences(self):
        if self.preferences:
            from cli_dispatcher.atomic_state import write_state
            write_state(self.preferences,json.dumps(dict(
                layout_version=3,position=self.position,side=self.side,mode=self.mode,docked=self.docked,
                size=list(self.compact_size),expanded_size=list(self.expanded_size))))

    @property
    def size(self):
        return self.expanded_size if self.expanded else self.compact_size

    def _apply_panel_size(self):
        if self.window and not self.collapsed and getattr(self.window,'native',None) is not None:
            from cli_dispatcher.window_behavior import place
            place(self.window,position=self.position or self.tab_anchor,side=self.side,size=self.size,
                  expanded=self.expanded,show=False)

    def set_panel_expanded(self, expanded):
        if type(expanded) is not bool:raise ValueError('Неверный режим размера пульта')
        with self.lock:
            if self.expanded != expanded:
                self.expanded=expanded
                self._apply_panel_size()
            return dict(size=list(self.size))

    def resize_panel(self, width, height):
        """Owner-driven DIP size. Does not arm send or touch journals."""
        from cli_dispatcher.mini_geometry import clamp_size
        with self.lock:
            size=clamp_size(width,height,expanded=self.expanded)
            if size != self.size:
                if self.expanded:self.expanded_size=size
                else:self.compact_size=size
                self._save_preferences()
                self._apply_panel_size()
            return dict(size=list(self.size))

    def snapshot(self):
        # Rendering either window never invokes the observer or creates a grant.
        with self.lock:
            # Pointer Access Denied is UI-edge only — never surface as a transport fault.
            ui_error=self.window_error
            if isinstance(ui_error,str) and 'GetCursorPos' in ui_error:
                ui_error=''
            result=dict(deepcopy(self.data),mini_window_error=ui_error,mini_topmost=self.topmost,mini_side=self.side,
                        mini_window_lifecycle=dict(self.lifecycle),mini_size=list(self.size),
                        mini_collapsed=self.collapsed,mini_placement=('docked-'+self.side if self.docked else 'floating'),mini_chats=deepcopy(self.chat_list.get('gpt',[])))
            # The worker can be blocked inside a long Codex turn. Read lane
            # activity directly so the UI does not keep showing the old snapshot.
            hub=getattr(self.service, '_multi_agent_hub', None)
            if hub is not None and callable(getattr(hub, 'activity_snapshot', None)):
                activity=hub.activity_snapshot()
                cached={row.get('alias'):row for row in (result.get('multi_agents') or {}).get('agents', [])}
                agents=[]
                for current in activity.get('agents', []):
                    row=dict(cached.get(current.get('alias')) or {}, **current)
                    if current.get('busy'):
                        row['status']='busy'
                    elif current.get('stopped'):
                        row['status']='unavailable'
                    elif row.get('status')=='busy':
                        row['status']='available' if row.get('availability')=='available' else 'unavailable'
                    agents.append(row)
                result['multi_agents']=dict(agents=agents,global_stop=activity.get('global_stop', False),
                                            default_alias=activity.get('default_alias', ''),
                                            max_parallel=activity.get('max_parallel', 2))
            if (result.get('observer_ready') or result.get('gpt_boundary_found')) and time.monotonic()-result.get('_mini_cached_at',0)>5:
                result.update(gpt_boundary_found=False,observer_ready=False,observation_restored=False,live_available=False)
            result.pop('_mini_cached_at',None)
            return result

    def set_topmost(self, enabled):
        raise ValueError('Закрепление пульта отключено')

    def activate_input(self):
        if self.window:
            from cli_dispatcher.mini_native import activate_from_pointer
            activate_from_pointer(self.window)
        return dict(active=True)

    def move(self, dx, dy):
        if (type(dx) is not int or type(dy) is not int or abs(dx)>40 or abs(dy)>40):
            raise ValueError('Недопустимый шаг перемещения')
        if self.window:self.window.move(self.window.x+dx,self.window.y+dy)
        return dict(moved=True)

    def open_chat_picker(self):
        if self.show_main is None:raise ValueError('Основное окно недоступно')
        with self.lock:self.selector_request+=1
        self.show_main()  # Explicit user request only.
        return dict(open=True)

    def select_chat(self, key):
        # Existing production backend alone decides whether pin/target may change.
        with self.lock:
            if self.data.get('project_busy') or self.data.get('state') in ('sending_cursor','waiting_cursor','sending_gpt','uncertain','paused_restart','blocked','finalizing_unsent'):
                raise ValueError('Смена чата запрещена до завершения текущей передачи')
            if not any(r.get('key')==key for r in self.chat_list.get('gpt',[])):
                raise ValueError('Выберите точный key доступного чата')
        result=self.service.auto_connect_auto_transfer_chats(key,'')
        self._chat_refresh=0
        return result

    def _publish_cursor_status(self):
        """Cursor identity does not read GPT. Publish it before a slow GPT poll."""
        view = getattr(self.service, 'automatic_cursor_view', None)
        if not callable(view):
            return {}
        try:
            extra = view()
        except Exception:
            return {}
        if not isinstance(extra, dict):
            return {}
        with self.lock:
            self.data.update(extra)
        return extra

    def _read_live_state(self):
        read = self.service.get_auto_transfer_live_state
        if 'status_timeout' in inspect.signature(read).parameters:
            return read(status_timeout=_GPT_STATUS_TIMEOUT)
        return read()

    def _fresh_binding(self):
        """Current pin and auto-send switch, without another Cursor read."""
        view = getattr(self.service, 'automatic_cursor_view', None)
        if not callable(view):
            return {}
        try:
            extra = view(refresh=False)
        except TypeError:
            return {}
        except Exception:
            return {}
        if not isinstance(extra, dict):
            return {}
        return {key: extra[key] for key in (
            'automatic_cursor', 'automatic_cursor_chats', 'automatic_send', 'answer_auto_copy',
            'gpt_return', 'multi_agents', 'gpt_channels')
            if key in extra}

    def _publish_extension_mini(self, state, cursor):
        """Mini-pult fields for the Chrome-extension source. No CDP/anchor/floor."""
        ext = state.get('extension') or {}
        recording = bool(ext.get('recording') and ext.get('pin_match'))
        # Live state (incl. answer auto-copy poll) wins over the earlier cursor snapshot.
        # The permission and the selected chat are read again afterwards: the first
        # snapshot was taken before this poll's slow read, so an arm or a chat
        # switch during it would otherwise be published as still off / still old.
        merged = dict(cursor or {})
        merged.update(state)
        merged.update(self._fresh_binding())
        state = merged
        state.update(
            mini_poll_error='', error='', connection_error='',
            gpt_cdp_available=None, gpt_pin_confirmed=recording, gpt_boundary_found=None,
            observer_ready=recording, boundary_retry_pending=False, ordering_status='extension',
            observation_note='', observation_recovery=None, observation_restored=False,
            mini_chat_available=recording, mini_controller_connected=recording,
            mini_chat_title='Наблюдаемый GPT-чат (расширение)' if recording else 'Наблюдение в обычном Chrome не начато',
            mini_chat_pin=ext.get('pin'), mini_task='', live_available=False,
        )
        with self.lock:
            self.data = dict(deepcopy(state), _mini_cached_at=time.monotonic())

    def poll_once(self):
        with self.poll_lock:
            cursor = self._publish_cursor_status()
            try:
                chat_list=self.chat_list
                state = self._read_live_state()
                if state.get('transfer_source')=='extension':
                    # The Chrome-extension source observes in ordinary Chrome. Readiness
                    # comes from the local inbox, never from the service CDP, the old
                    # anchor, or the server floor. Skip the reserve/CDP computation.
                    self._publish_extension_mini(state, cursor)
                    return
                if not self.collapsed and time.monotonic()-self._chat_refresh>=10 and hasattr(self.service,'list_auto_transfer_chats'):
                    chat_list=self.service.list_auto_transfer_chats('auto')
                    self._chat_refresh=time.monotonic()
                if cursor:
                    state.update(cursor)
                if self.background_chrome:
                    state['mini_chrome']=self.background_chrome(state)
                lane = self.service.acp_pair if state.get('cursor_transport') == 'acp' else self.service.auto_transfer_live
                engine = getattr(lane, 'engine', None)
                grant = getattr(engine, 'grant', None) or {}
                preview = state.get('preview') or {}
                history = getattr(engine, 'data', {}).get('history', [])
                last = next((h for h in reversed(history) if h.get('operation_id') == state.get('operation_id')
                             and h.get('event') == 'local_cli_result'), {})
                acp = state.get('cursor_transport') == 'acp'
                if acp:
                    from cli_dispatcher.providers.cursor_cli import find_agent_cmd
                    state['mini_cli_found'] = bool(find_agent_cmd())
                resolver = getattr(self.service, '_resolve_acp_project', None)
                selected = resolver() if acp and resolver else ''
                project = preview.get('project') or grant.get('project') or last.get('project') or selected or ''
                executor = ('Cursor CLI Auto' if project and Path(project).name != 'acp_pair_workspace'
                            else 'Cursor ACP · только текст') if acp else 'Cursor CDP'
                binding=getattr(self.service,'auto_transfer_binding',None) or {}
                catalog=getattr(self.service,'auto_chat_catalog',None)
                # Saved names are labels, never evidence of chat identity.
                pin=state.get('selected_gpt_pin') or state.get('gpt_pin') or binding.get('selected_gpt_pin') or state.get('confirmed_gpt_pin')
                chats=getattr(catalog,'data',{}).get('chats',{})
                title=(chats.get(pin) or {}).get('title') if pin else None
                cdp=state.get('gpt_cdp_available')
                if cdp is None:
                    cdp=chat_list.get('chrome_available')
                pin_confirmed=bool(pin and state.get('confirmed_gpt_pin')==pin and cdp is not False)
                target=state.get('opened_gpt_target_id')
                if pin_confirmed and target:
                    # Catalog discovery can lag the pinned DOM read. Display the
                    # current target and its status from the same poll snapshot.
                    key='gpt:'+pin+':'+target
                    rows=chat_list.get('gpt',[])
                    entry=next((row for row in rows if row.get('pin')==pin), None)
                    saved=chats.get(pin) or {}
                    if entry is not None or (saved and not saved.get('picker_hidden')):
                        row=dict(entry or saved,key=key,target_id=target,state='available',
                                 available=True,status='Открыт · pin подтверждён')
                        rows=[row if item is entry else item for item in rows] if entry is not None else [*rows,row]
                        chat_list=dict(chat_list,gpt=rows)
                        state['selected_gpt_key']=key
                state.update(mini_chat_title=title or pin or 'Чат не выбран',mini_chat_pin=pin,
                    gpt_cdp_available=cdp,gpt_pin_confirmed=pin_confirmed,
                    mini_chat_available=bool(pin_confirmed and not state.get('connection_error') and not state.get('error')),
                    mini_poll_error='', mini_controller_connected=engine is not None,
                    mini_project=project,
                    mini_task=preview.get('payload') or grant.get('payload') or (getattr(lane,'command',None) or {}).get('text') or '',
                    mini_executor=executor,
                    mini_cli_transfer_verified=bool(
                        engine and engine.data.get('state')=='complete' and not preview and not grant
                        and state.get('operation_id')==engine.data.get('operation_id')
                        and pin and last.get('gpt_pin')==pin and last.get('verified_executor')=='agent_p'
                        and selected and last.get('project')==selected))
                with self.lock:
                    self.chat_list=chat_list
                    self.data = dict(deepcopy(state),_mini_cached_at=time.monotonic())
            except Exception as exc:
                with self.lock:
                    self.data.update(mini_poll_error=str(exc), gpt_cdp_available=None, gpt_pin_confirmed=False,
                                     gpt_boundary_found=False, observer_ready=False,
                                     observation_recovery=None, observation_restored=False,
                                     mini_chat_available=False, live_available=False)

    def _run(self):
        while not self.closed.is_set():
            self.poll_once()
            if self.closed.wait(self.interval):
                break

    def shutdown(self):
        with self.lock:
            if self.closed.is_set():
                return
            self.closed.set()
            if self.window:
                self.window.destroy()
        # No stop/grant/journal calls here. Whole-app teardown remains the launcher’s.
