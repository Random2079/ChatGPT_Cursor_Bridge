# Desktop (+ optional Taskbar) shortcut for Bridge React R1 fixture only.
# Does NOT touch CLI Chat Dispatcher / Tk Bridge shortcuts.
param(
    [switch]$PinTaskbar,
    [switch]$UseWscript
)

$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Exe = Join-Path $Repo "launch\ReactR1Launcher.exe"
$Vbs = Join-Path $Repo "launch_react_fixture.vbs"
$Gui = Join-Path $Repo "launch_react_gui.py"
$IcoSrc = Join-Path $Repo "launch\app.ico"
$IcoPin = Join-Path $Repo "launch\react_r1_taskbar.ico"
$Aumid = "Yan.DS.BridgeReactR1Fixture"
$Display = "Bridge — React (тестовый)"

function Find-Pythonw {
    $cmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $root = Join-Path $env:LOCALAPPDATA "Programs\Python"
    if (Test-Path $root) {
        $hit = Get-ChildItem $root -Filter pythonw.exe -Recurse -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

function Set-ShortcutAumid {
    param([string]$LnkPath, [string]$AppId, [string]$RelaunchCmd, [string]$RelaunchName, [string]$IconPath)
    $code = @"
using System;
using System.Runtime.InteropServices;

public static class ReactR1LnkAumid {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
    void GetIDList(out IntPtr ppidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszName, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszDir, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszArgs, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
    void GetHotkey(out short pwHotkey);
    void SetHotkey(short wHotkey);
    void GetShowCmd(out int piShowCmd);
    void SetShowCmd(int iShowCmd);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszIconPath, int cch, out int piIcon);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
    void Resolve(IntPtr hwnd, uint fFlags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
  }
  [ComImport, Guid("0000010b-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPersistFile {
    void GetClassID(out Guid pClassID);
    [PreserveSig] int IsDirty();
    void Load([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, uint dwMode);
    void Save([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, bool fRemember);
    void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string pszFileName);
    void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string ppszFileName);
  }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPropertyStore {
    uint GetCount(out uint cProps);
    uint GetAt(uint iProp, out PROPERTYKEY pkey);
    uint GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
    uint SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);
    uint Commit();
  }
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  struct PROPERTYKEY { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Sequential)]
  struct PROPVARIANT {
    public ushort vt;
    public ushort wReserved1, wReserved2, wReserved3;
    public IntPtr p;
    public int p2;
  }
  static readonly Guid CLSID_ShellLink = new Guid("00021401-0000-0000-C000-000000000046");
  static readonly Guid FMTID_AppUserModel = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");

  static PROPVARIANT PvString(string s) {
    return new PROPVARIANT { vt = 31, p = Marshal.StringToCoTaskMemUni(s) };
  }
  static void FreePv(ref PROPVARIANT pv) {
    if (pv.vt == 31 && pv.p != IntPtr.Zero) Marshal.FreeCoTaskMem(pv.p);
    pv = new PROPVARIANT();
  }

  public static void Apply(string lnk, string appId, string relaunch, string display, string icon) {
    var t = Type.GetTypeFromCLSID(CLSID_ShellLink);
    object link = Activator.CreateInstance(t);
    var pf = (IPersistFile)link;
    pf.Load(lnk, 0);
    var store = (IPropertyStore)link;
    var keyId = new PROPERTYKEY { fmtid = FMTID_AppUserModel, pid = 5 };
    var keyCmd = new PROPERTYKEY { fmtid = FMTID_AppUserModel, pid = 2 };
    var keyName = new PROPERTYKEY { fmtid = FMTID_AppUserModel, pid = 4 };
    var keyIcon = new PROPERTYKEY { fmtid = FMTID_AppUserModel, pid = 3 };
    var v1 = PvString(appId); store.SetValue(ref keyId, ref v1); FreePv(ref v1);
    if (!string.IsNullOrEmpty(relaunch)) {
      var v2 = PvString(relaunch); store.SetValue(ref keyCmd, ref v2); FreePv(ref v2);
    }
    if (!string.IsNullOrEmpty(display)) {
      var v3 = PvString(display); store.SetValue(ref keyName, ref v3); FreePv(ref v3);
    }
    if (!string.IsNullOrEmpty(icon)) {
      var v4 = PvString(icon); store.SetValue(ref keyIcon, ref v4); FreePv(ref v4);
    }
    store.Commit();
    pf.Save(lnk, true);
    Marshal.ReleaseComObject(store);
    Marshal.ReleaseComObject(pf);
    Marshal.ReleaseComObject(link);
  }
}
"@
    try {
        if (-not ("ReactR1LnkAumid" -as [type])) {
            Add-Type -TypeDefinition $code -Language CSharp -ErrorAction Stop
        }
        # OneDrive Desktop often denies in-place IPropertyStore writes — edit a temp copy.
        $tmp = Join-Path $env:TEMP ("react-r1-aumid-" + [guid]::NewGuid().ToString('N') + ".lnk")
        Copy-Item -Force $LnkPath $tmp
        [ReactR1LnkAumid]::Apply($tmp, $AppId, $RelaunchCmd, $RelaunchName, $IconPath)
        Copy-Item -Force $tmp $LnkPath
        Remove-Item -Force $tmp -ErrorAction SilentlyContinue
    } catch {
        Write-Host "WARN: could not set AppUserModelID on lnk: $($_.Exception.Message)"
    }
}

function New-ReactR1Shortcut {
    param([string]$LnkPath)

    if (-not (Test-Path $IcoSrc)) { throw "Missing icon: $IcoSrc" }
    Copy-Item -Force $IcoSrc $IcoPin

    $sh = New-Object -ComObject WScript.Shell
    $s = $sh.CreateShortcut($LnkPath)
    $s.WorkingDirectory = "$Repo"
    $s.WindowStyle = 1
    $relaunch = $null

    if (-not $UseWscript -and (Test-Path $Exe)) {
        $s.TargetPath = "$Exe"
        $s.Arguments = ""
        $s.Description = "Bridge React R1 fixture (ReactR1Launcher)"
        $relaunch = "`"$Exe`""
        Write-Host "  → exe $Exe"
    } elseif ($UseWscript) {
        if (-not (Test-Path $Vbs)) { throw "Missing launch_react_fixture.vbs" }
        $Wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
        $s.TargetPath = $Wscript
        $s.Arguments = "//nologo `"$Vbs`""
        $s.Description = "Bridge React R1 fixture (wscript fallback)"
        $relaunch = "`"$Wscript`" //nologo `"$Vbs`""
        Write-Host "  → wscript $Vbs"
    } else {
        $pyw = Find-Pythonw
        if (-not $pyw) { throw "pythonw.exe not found; build ReactR1Launcher.exe first" }
        if (-not (Test-Path $Gui)) { throw "Missing launch_react_gui.py" }
        $s.TargetPath = $pyw
        $s.Arguments = "`"$Gui`""
        $s.Description = "Bridge React R1 fixture (pythonw fallback)"
        $relaunch = "`"$pyw`" `"$Gui`""
        Write-Host "  → $pyw $Gui"
    }

    $s.IconLocation = "$IcoPin,0"
    $s.Save()

    Set-ShortcutAumid -LnkPath $LnkPath -AppId $Aumid -RelaunchCmd $relaunch `
        -RelaunchName $Display -IconPath "$IcoPin,0"

    # Prefer Python propsys (OneDrive Desktop often denies C# IPropertyStore in-place).
    $py = Get-Command python.exe -ErrorAction SilentlyContinue
    $stamp = Join-Path $Repo "tools\_stamp_react_r1_lnk_aumid.py"
    if ($py -and (Test-Path $stamp)) {
        & $py.Source $stamp $LnkPath 2>&1 | ForEach-Object { Write-Host $_ }
    }

    Write-Host "OK: $LnkPath"
}

$Desktop = [Environment]::GetFolderPath("Desktop")
$DesktopLnk = Join-Path $Desktop "Bridge — React (тестовый).lnk"
New-ReactR1Shortcut -LnkPath $DesktopLnk

if ($PinTaskbar) {
    $pinDir = Join-Path $env:APPDATA "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
    if (-not (Test-Path $pinDir)) { New-Item -ItemType Directory -Path $pinDir | Out-Null }
    $pinLnk = Join-Path $pinDir "Bridge — React (тестовый).lnk"
    New-ReactR1Shortcut -LnkPath $pinLnk
    foreach ($bare in @("Python.lnk", "pythonw.lnk")) {
        $path = Join-Path $pinDir $bare
        if (Test-Path $path) {
            $chk = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
            if ([string]::IsNullOrWhiteSpace($chk.Arguments)) {
                Remove-Item -Force $path
                Write-Host "Removed empty Taskbar $bare (would not start Bridge)."
            }
        }
    }
    Write-Host "Taskbar pin written. Unpin any old Python pin first."
}

try { & "$env:SystemRoot\System32\ie4uinit.exe" -show | Out-Null } catch { }

Write-Host ""
Write-Host "Как закрепить правильно:"
Write-Host "  1) Запустить из Desktop «Bridge — React (тестовый)»"
Write-Host "  2) ПКМ по кнопке Bridge на панели → Закрепить на панели задач"
Write-Host "  или: .\tools\install_react_r1_shortcut.ps1 -PinTaskbar"
Write-Host "Не закрепляйте голый pythonw / Python."
