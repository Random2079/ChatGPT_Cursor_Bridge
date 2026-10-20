# Launch

## Рекомендуется (панель задач)

1. Собрать stub: `.\tools\build_launcher.ps1` → `launch\BridgeLauncher.exe`
2. Ярлык: `.\tools\install_desktop_shortcut.ps1` → Desktop `ChatGPT Cursor Bridge.lnk`
3. Запусти раз → на панели задач ПКМ по иконке → **Закрепить на панели задач**

`BridgeLauncher.exe` — тонкий C# WinExe (`net8.0-windows`, framework-dependent) с
`AppUserModelID=Yan.DS.ChatGPTCursorBridge`. Только стартует `pythonw launch_gui.py`.
**Правки Python / bridge не требуют пересборки launcher** — pin на панели задач остаётся.

Нужен установленный **.NET 8 runtime** (SDK тоже ок). После смены stub:
`.\tools\build_launcher.ps1` → `.\tools\install_desktop_shortcut.ps1`.

## Как у YouTube / HH

У YT/HH Desktop `.lnk` часто смотрят на `wscript` + `launch.vbs`. Отдельный C# launcher
(SubtitleLauncher и т.п.) — для стабильного pin. Здесь сразу stub `.exe`, не `wscript`.

## Fallback без dotnet

```text
wscript.exe //nologo launch.vbs
```

или `python app.py`.
