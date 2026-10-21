# Desktop (+ optional Taskbar) pin-friendly shortcut for CLI Chat Dispatcher.
# Sets AppUserModelID / Relaunch* so pin does not collapse to bare Python.
param(
    [switch]$PinTaskbar
)

$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..")
$Gui = Join-Path $Repo "launch_gui.py"
$IcoSrc = Join-Path $Repo "launch\app.ico"
$IcoPin = Join-Path $Repo "launch\dispatcher_taskbar.ico"
$Aumid = "Yan.DS.CliChatDispatcher"
$DisplayName = "CLI Chat Dispatcher"

function Find-Pythonw {
    $preferred = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\pythonw.exe"
    if (Test-Path $preferred) { return $preferred }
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

public static class CliDispLnkAumid {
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
    // STGM_READWRITE|STGM_SHARE_EXCLUSIVE — Load(0)=READ only → Save gets Access Denied
    pf.Load(lnk, 0x12);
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
        if (-not ("CliDispLnkAumid" -as [type])) {
            Add-Type -TypeDefinition $code -Language CSharp -ErrorAction Stop
        }
        [CliDispLnkAumid]::Apply($LnkPath, $AppId, $RelaunchCmd, $RelaunchName, $IconPath)
    } catch {
        Write-Host "WARN: could not set AppUserModelID on lnk: $($_.Exception.Message)"
    }
}

function New-DispatcherShortcut {
    param([string]$LnkPath)

    if (-not (Test-Path $Gui)) { throw "Missing launch_gui.py: $Gui" }
    if (-not (Test-Path $IcoSrc)) { throw "Missing icon: $IcoSrc" }
    Copy-Item -Force $IcoSrc $IcoPin

    $pyw = Find-Pythonw
    if (-not $pyw) { throw "pythonw.exe not found" }

    # Build in %TEMP% then copy — OneDrive Desktop often denies IPropertyStore on live .lnk
    $tmp = Join-Path $env:TEMP ("cli-disp-" + [guid]::NewGuid().ToString("n") + ".lnk")
    $sh = New-Object -ComObject WScript.Shell
    $s = $sh.CreateShortcut($tmp)
    $s.TargetPath = "$pyw"
    $s.Arguments = "`"$Gui`""
    $s.WorkingDirectory = "$Repo"
    $s.WindowStyle = 7
    $s.Description = "CLI Chat Dispatcher (pythonw — pin-friendly)"
    $s.IconLocation = "$IcoPin,0"
    $s.Save()

    $relaunch = "`"$pyw`" `"$Gui`""
    Set-ShortcutAumid -LnkPath $tmp -AppId $Aumid -RelaunchCmd $relaunch `
        -RelaunchName $DisplayName -IconPath "$IcoPin,0"

    $destDir = Split-Path $LnkPath -Parent
    if (-not (Test-Path $destDir)) { New-Item -ItemType Directory -Path $destDir | Out-Null }
    Copy-Item -Force $tmp $LnkPath
    Remove-Item -Force $tmp -ErrorAction SilentlyContinue

    Write-Host "OK: $LnkPath"
    Write-Host "  → $pyw $Gui"
    Write-Host "  AUMID=$Aumid"
}

# Prefer Start Menu (not OneDrive Desktop — often STG_E_ACCESSDENIED on AUMID props).
$Programs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ProgramsLnk = Join-Path $Programs "CLI Chat Dispatcher.lnk"
New-DispatcherShortcut -LnkPath $ProgramsLnk

$Desktop = [Environment]::GetFolderPath("Desktop")
$DesktopLnk = Join-Path $Desktop "CLI Chat Dispatcher.lnk"
try {
    New-DispatcherShortcut -LnkPath $DesktopLnk
} catch {
    Write-Host "WARN: Desktop shortcut skipped ($($_.Exception.Message))"
    Write-Host "      Use Start Menu: $ProgramsLnk"
}

if ($PinTaskbar) {
    $pinDir = Join-Path $env:APPDATA "Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
    if (-not (Test-Path $pinDir)) { New-Item -ItemType Directory -Path $pinDir | Out-Null }
    $pinLnk = Join-Path $pinDir "CLI Chat Dispatcher.lnk"
    New-DispatcherShortcut -LnkPath $pinLnk

    $barePy = Join-Path $pinDir "Python.lnk"
    if (Test-Path $barePy) {
        $chk = (New-Object -ComObject WScript.Shell).CreateShortcut($barePy)
        if ([string]::IsNullOrWhiteSpace($chk.Arguments)) {
            Remove-Item -Force $barePy
            Write-Host "Removed empty Taskbar Python.lnk (no script)."
        }
    }
    Write-Host "Taskbar pin written. Unpin old Python first if it is still there."
}

try { & "$env:SystemRoot\System32\ie4uinit.exe" -show | Out-Null } catch { }

Write-Host ""
Write-Host "Pin tip: ПКМ по ярлыку в Пуск → Закрепить на панели задач"
Write-Host "     Start Menu: $ProgramsLnk"
Write-Host "     or: .\tools\install_cli_dispatcher_shortcut.ps1 -PinTaskbar"
Write-Host "После закрепа открой Dispatcher из этого ярлыка один раз (окно получит AUMID)."
