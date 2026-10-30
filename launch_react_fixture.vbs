' Ярлык Desktop «Bridge — React (тестовый)» → wscript.exe + этот .vbs.
' Только R1 fixture (desktop_fixture_main). Tk CLI Chat Dispatcher не трогаем.
Option Explicit

Dim sh, fso, dir, wrapper, entry, pythonw, python, logPath, probePath
Dim probeRc, errText, guiExe, winStyle, msgTitle, distHtml

msgTitle = "Bridge — React (тестовый)"

Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")

dir = fso.GetParentFolderName(WScript.ScriptFullName)
wrapper = dir & "\launch_react_gui.py"
entry = dir & "\desktop_fixture_main.py"
distHtml = dir & "\desktop_ui\dist\index.html"
logPath = dir & "\_react_fixture_launch_error.log"
probePath = dir & "\_react_fixture_probe.log"

If Not fso.FileExists(wrapper) Then
  MsgBox "Не найден launch_react_gui.py:" & vbCrLf & wrapper, vbCritical, msgTitle
  WScript.Quit 1
End If

If Not fso.FileExists(entry) Then
  MsgBox "Не найден desktop_fixture_main.py:" & vbCrLf & entry, vbCritical, msgTitle
  WScript.Quit 1
End If

If Not fso.FileExists(distHtml) Then
  MsgBox "Нет сборки React UI:" & vbCrLf & distHtml & vbCrLf & vbCrLf & _
         "В папке desktop_ui выполните:" & vbCrLf & _
         "  npm ci" & vbCrLf & _
         "  npm run build", vbCritical, msgTitle
  WScript.Quit 1
End If

sh.CurrentDirectory = dir
pythonw = FindExe("pythonw.exe")
python = FindExe("python.exe")

If python = "" And pythonw = "" Then
  MsgBox "pythonw/python не найдены в PATH и в %LOCALAPPDATA%\Programs\Python." & vbCrLf & _
         "Установите Python 3.12+ и повторите.", vbCritical, msgTitle
  WScript.Quit 1
End If

If python <> "" Then
  On Error Resume Next
  If fso.FileExists(probePath) Then fso.DeleteFile probePath, True
  On Error GoTo 0
  probeRc = sh.Run( _
    "cmd /c """"" & python & """ -c ""import webview"" 1>""" & probePath & """ 2>&1""", _
    0, True)
  If probeRc <> 0 Then
    errText = ReadLogTail(probePath, 1200)
    If errText = "" Then errText = "(пусто в _react_fixture_probe.log, код " & probeRc & ")"
    MsgBox "Не удалось импортировать pywebview." & vbCrLf & vbCrLf & _
           errText & vbCrLf & vbCrLf & _
           "Установите зависимости:" & vbCrLf & _
           "  python -m pip install -r requirements-desktop.txt" & vbCrLf & vbCrLf & _
           "Лог: " & probePath, vbCritical, msgTitle
    WScript.Quit 1
  End If
End If

If Not WebView2Present() Then
  MsgBox "WebView2 Runtime не найден." & vbCrLf & vbCrLf & _
         "Установите Microsoft Edge WebView2 Runtime и повторите запуск." & vbCrLf & _
         "Другой режим (Tk / браузер) автоматически не подключается." & vbCrLf & vbCrLf & _
         "https://developer.microsoft.com/microsoft-edge/webview2/", _
         vbCritical, msgTitle
  WScript.Quit 1
End If

If pythonw <> "" Then
  guiExe = pythonw
  winStyle = 1
Else
  guiExe = python
  winStyle = 1
End If

AppendLaunchLine logPath, "vbs -> " & guiExe & " " & Chr(34) & wrapper & Chr(34)
sh.Run Chr(34) & guiExe & Chr(34) & " " & Chr(34) & wrapper & Chr(34), winStyle, False

Function WebView2Present()
  Dim pv
  WebView2Present = False
  pv = RegPv("HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv")
  If pv = "" Then pv = RegPv("HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv")
  If pv = "" Then pv = RegPv("HKCU\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}\pv")
  If pv <> "" And pv <> "0.0.0.0" Then
    WebView2Present = True
    Exit Function
  End If
  If fso.FolderExists("C:\Program Files (x86)\Microsoft\EdgeWebView\Application") Then
    WebView2Present = True
  End If
End Function

Function RegPv(path)
  On Error Resume Next
  RegPv = CStr(sh.RegRead(path))
  If Err.Number <> 0 Then RegPv = ""
  On Error GoTo 0
End Function

Function StampNow()
  Dim d
  d = Now
  StampNow = Year(d) & "-" & Right("0" & Month(d), 2) & "-" & Right("0" & Day(d), 2) & " " & _
             Right("0" & Hour(d), 2) & ":" & Right("0" & Minute(d), 2) & ":" & Right("0" & Second(d), 2)
End Function

Sub AppendLaunchLine(path, msg)
  Dim ts
  On Error Resume Next
  Set ts = fso.OpenTextFile(path, 8, True)
  If Err.Number = 0 Then
    ts.WriteLine "[" & StampNow() & "] " & msg
    ts.Close
  End If
  On Error GoTo 0
End Sub

Function ReadLogTail(path, maxChars)
  Dim ts, all
  ReadLogTail = ""
  If Not fso.FileExists(path) Then Exit Function
  On Error Resume Next
  Set ts = fso.OpenTextFile(path, 1, False, 0)
  If Err.Number <> 0 Then
    On Error GoTo 0
    Exit Function
  End If
  all = ts.ReadAll
  ts.Close
  On Error GoTo 0
  If Len(all) > maxChars Then
    ReadLogTail = Right(all, maxChars)
  Else
    ReadLogTail = all
  End If
End Function

Function FindExe(name)
  Dim e, p, parts, i, folder, subf, hit
  FindExe = ""
  On Error Resume Next
  e = sh.ExpandEnvironmentStrings("%PATH%")
  On Error GoTo 0
  parts = Split(e, ";")
  For i = LBound(parts) To UBound(parts)
    p = Trim(parts(i))
    If p <> "" Then
      If Right(p, 1) <> "\" Then p = p & "\"
      If fso.FileExists(p & name) Then
        FindExe = p & name
        Exit Function
      End If
    End If
  Next
  p = sh.ExpandEnvironmentStrings("%LOCALAPPDATA%\Programs\Python")
  If fso.FolderExists(p) Then
    Set folder = fso.GetFolder(p)
    For Each subf In folder.SubFolders
      hit = subf.Path & "\" & name
      If fso.FileExists(hit) Then
        FindExe = hit
        Exit Function
      End If
    Next
  End If
End Function
