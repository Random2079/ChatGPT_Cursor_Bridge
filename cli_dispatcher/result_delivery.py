"""Background Windows delivery. No browser, focus, Send or agent execution."""
import base64
import os
import subprocess


def copy_result(text):
    from bridge.clipboard_util import write_clipboard
    import pyperclip
    if not isinstance(text, str):
        raise TypeError('Ответ должен быть текстом')
    write_clipboard(text)
    if pyperclip.paste() != text:
        raise RuntimeError('Не удалось подтвердить содержимое буфера обмена')


def notify_result(copied):
    """Submit a native tray notification without any foreground application window.

    Success means submitted to Windows; Focus Assist may suppress its display.
    Only constant notification text enters the hidden helper, never the answer.
    """
    if os.name != 'nt':
        raise RuntimeError('Уведомления доступны только в Windows')
    message = ('Cursor завершил задачу. Ответ скопирован' if copied else
               'Cursor завершил задачу. Ответ сохранён в Bridge; буфер недоступен')
    script = """$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$icon=New-Object System.Windows.Forms.NotifyIcon
try {
 $icon.Icon=[System.Drawing.SystemIcons]::Information
 $icon.Text='Bridge'
 $icon.Visible=$true
 $icon.ShowBalloonTip(5000,'Bridge','MESSAGE',[System.Windows.Forms.ToolTipIcon]::Info)
 $until=[DateTime]::UtcNow.AddSeconds(6)
 while([DateTime]::UtcNow -lt $until){[System.Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 100}
} finally {$icon.Dispose()}
""".replace('MESSAGE', message)
    encoded=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-WindowStyle','Hidden',
                           '-EncodedCommand',encoded], creationflags=subprocess.CREATE_NO_WINDOW,
                          capture_output=True,timeout=15)
    if result.returncode:
        raise RuntimeError('Windows notification failed: '+result.stderr.decode(errors='replace')[-1000:])


def deliver_result(text):
    status={}
    try:
        copy_result(text)
        status.update(clipboard_status='copied',clipboard_error='')
    except Exception as exc:
        status.update(clipboard_status='error',clipboard_error=str(exc))
    try:
        notify_result(status['clipboard_status']=='copied')
        status.update(notification_status='submitted',notification_error='')
    except Exception as exc:
        status.update(notification_status='error',notification_error=str(exc))
    return status
