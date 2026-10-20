# Launch

## Desktop + панель задач (синхрон)

```text
.\tools\install_desktop_shortcut.ps1 -PinTaskbar
```

Что получается:

- Desktop `ChatGPT Cursor Bridge.lnk`
- Taskbar pin с тем же target/args/icon
- Target: `pythonw.exe` + `launch_gui.py` (как рабочий pin у **Cursor TTS**)
- Иконка: `launch\bridge_taskbar.ico` (копия `app.ico`, отдельное имя — сброс кэша Windows)

**Почему раньше pin «не запускал»:** на панели часто оказывался голый `Python.lnk` → `pythonw` **без** аргументов. С Desktop ярлык с `launch.vbs`/`pythonw`+script работал. Скрипт пишет нормальный pin и удаляет пустой `Python.lnk`, если он без args.

**Почему иконка «не менялась»:** файл `app.ico` уже был новый, Explorer держал старый кэш по старому пути. Теперь путь `bridge_taskbar.ico`.

**Почему после закрепа снова Python:** живое окно — процесс `pythonw.exe`, Windows по умолчанию рисует его иконку. При старте GUI выставляются
`AppUserModel.RelaunchIconResource` / `RelaunchCommand` (`bridge/win_taskbar.py`).  
Нужно: снять старый pin Python → запустить Bridge с Desktop → ПКМ по **кнопке Bridge на панели** → Закрепить (или `-PinTaskbar`).

ПКМ по Desktop-ярлыку → Закрепить — тоже ок, если pin ещё не ставили через `-PinTaskbar`.

## ASR / C# stub

`BridgeLauncher.exe` режет Defender ASR. Только с `.\tools\allow_bridge_launcher.ps1` (админ) + `-UseExe`.

## Fallback

```text
wscript.exe //nologo launch.vbs
.\tools\install_desktop_shortcut.ps1 -UseWscript
```
