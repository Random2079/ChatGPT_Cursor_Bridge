# Launch

## Рекомендуется (панель задач) — без драки с Defender

Defender Exploit Guard (ASR `01443614-…`) **блокирует** свежий локальный
`BridgeLauncher.exe` → «Access denied». У YT/HH ярлык поэтому на **wscript**, не на свой C#.

1. `.\tools\install_desktop_shortcut.ps1`
2. Desktop → `ChatGPT Cursor Bridge.lnk` (иконка `launch\app.ico`)
3. ПКМ по **ярлыку** → **Закрепить на панели задач**  
   (не по живому python в панели — иначе общий pin на pythonw)

Цепочка: `wscript` → `launch.vbs` → `pythonw launch_gui.py`.  
Правки кода Bridge — без пересборки чего-либо; pin остаётся.

## Опционально: C# stub (если очень нужен .exe)

```text
.\tools\build_launcher.ps1
.\tools\allow_bridge_launcher.ps1   # от админа — ASR exclusion
.\tools\install_desktop_shortcut.ps1 -UseExe
```

`BridgeLauncher.exe` — тонкий WinExe + AUMID `Yan.DS.ChatGPTCursorBridge`.  
Без exclusion ASR его снова прибьёт.

## Fallback

```text
wscript.exe //nologo launch.vbs
```

или `python app.py`.
