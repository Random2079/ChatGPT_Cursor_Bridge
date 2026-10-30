"""Production entrypoint: R1 intentionally has no live providers."""
from pathlib import Path


def main():
    import webview
    webview.create_window('Bridge — подключение ещё не готово', html='''
      <html lang="ru"><meta charset="utf-8"><body style="font:18px Segoe UI;padding:32px">
      <h1>Bridge</h1><p>Подключение реальных агентов в React ещё не готово.</p>
      <p>Для проверки R1 запустите desktop_fixture_main.py.<br>
      Существующий Tkinter доступен через launch_gui.py.</p></body></html>''',
      width=800, height=500)
    webview.start(gui='edgechromium', debug=False)


if __name__ == '__main__':
    main()
