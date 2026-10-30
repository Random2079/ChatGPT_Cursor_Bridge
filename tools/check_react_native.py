"""Real WebView2 integration smoke, exclusively disposable fixture agents/data."""
import json
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop_fixture_main import make_service, launch


def main():
    root=Path(tempfile.mkdtemp(prefix='bridge-webview-'))/'fixture'
    service=make_service(root,delay=1)
    output=Path(__file__).resolve().parents[1]/'work'/'r1-native'
    output.mkdir(parents=True,exist_ok=True)
    result={'root':str(root),'renderer':'edgechromium','checks':[]}
    finished=threading.Event()
    def check(window):
        def wait(fn,seconds=20):
            end=time.monotonic()+seconds
            while time.monotonic()<end:
                value=fn()
                if value:return value
                time.sleep(.1)
            raise AssertionError('native wait timed out')
        def has(text):
            return window.evaluate_js('document.body.innerText.includes('+json.dumps(text)+')')
        def click(text):
            wait(lambda:window.evaluate_js('Array.from(document.querySelectorAll("button")).some(b=>b.textContent==='+json.dumps(text)+'&&!b.disabled)'))
            return window.evaluate_js('Array.from(document.querySelectorAll("button")).find(b=>b.textContent==='+json.dumps(text)+')?.click()')
        try:
            wait(lambda:has('Начать работу'))
            assert not service.store.list()
            click('Начать работу');wait(lambda:has('Подтвердить и запустить'))
            assert not service.store.list()
            result['checks'].append('prepare has no sends/executor/checks')
            click('Подтвердить и запустить')
            wait(lambda:service.store.list() and service.store.list()[0].state=='complete')
            wait(lambda:has('PASS: result.txt = ready'))
            result['checks'].append('UI → real runner → fixture file → host check → complete report')
            for width,height in [(1280,800),(960,620),(720,620)]:
                window.resize(width,height);time.sleep(.4)
                assert window.evaluate_js('document.documentElement.scrollWidth <= innerWidth+1')
                result['checks'].append(f'layout {width}x{height}: no horizontal overflow')
            window.resize(1100,780);time.sleep(.5)
            window.evaluate_js('document.querySelector("main").scrollTop=document.querySelector(".work").offsetTop-100')
            time.sleep(.2)
            # Capture this WebView's render surface, not unrelated desktop pixels.
            from System import Action
            from System.IO import MemoryStream
            from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
            saved=threading.Event()
            def capture():
                stream=MemoryStream()
                task=window.native.browser.webview.CoreWebView2.CapturePreviewAsync(
                    CoreWebView2CapturePreviewImageFormat.Png,stream)
                def done():
                    try:
                        task.GetAwaiter().GetResult()
                        (output/'complete.png').write_bytes(bytes(stream.ToArray()))
                    finally:
                        stream.Dispose();saved.set()
                task.GetAwaiter().OnCompleted(Action(done))
            window.native.browser.webview.Invoke(Action(capture))
            assert saved.wait(10)
            click('Логи');wait(lambda:has('Технические логи'));click('Закрыть')
            result['checks'].append('logs separate dialog')
            # Use second clean disposable project to avoid rewriting prior WIP.
            window.evaluate_js('document.querySelectorAll(".project")[1].click()')
            wait(lambda:service.catalog.selected==str(list(service.projects.values())[1]))
            click('Начать работу');wait(lambda:has('Подтвердить и запустить'))
            click('Подтвердить и запустить')
            wait(lambda:has('Остановить'));click('Остановить')
            wait(lambda:not service.busy)
            assert service.store.get(service.current_task).state=='stopped'
            result['checks'].append('native Stop never completes unexecuted work')
            result['ok']=True
        except Exception:
            result['ok']=False;result['error']=traceback.format_exc()
        finally:
            if service.busy:
                service.stop_task(service.operation)
                wait(lambda:not service.busy)
            (output/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False),flush=True)
            finished.set();window.destroy()
    def watchdog():
        if not finished.wait(90):
            (output/'timeout.txt').write_text('Native UI failed to become ready',encoding='utf-8')
            import os
            os._exit(2)
    threading.Thread(target=watchdog,daemon=True).start()
    launch(service,root,ready_callback=check)
    return 0 if result.get('ok') else 1


if __name__=='__main__':
    raise SystemExit(main())
