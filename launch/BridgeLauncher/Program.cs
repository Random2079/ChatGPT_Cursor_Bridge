using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

/// <summary>
/// Tiny WinExe stub so the Bridge can be pinned to the taskbar.
/// Always starts current launch_gui.py from the repo (no rebuild needed for Python edits).
/// Same pattern idea as SubtitleLauncher: stable AppUserModelID + pythonw.
/// </summary>
internal static class Program
{
    public const string AppUserModelId = "Yan.DS.ChatGPTCursorBridge";

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern int SetCurrentProcessExplicitAppUserModelID(string appID);

    [STAThread]
    private static int Main()
    {
        try
        {
            _ = SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
        }
        catch
        {
            /* non-fatal */
        }

        var exeDir = AppContext.BaseDirectory.TrimEnd(
            Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar
        );
        // Published to launch/ → repo root is parent. Source-run from bin/... → walk up.
        var root = FindRepoRoot(exeDir);
        if (root is null)
        {
            Message("Cannot find ChatGPT_Cursor_Bridge root (launch_gui.py / app.py).");
            return 1;
        }

        var gui = Path.Combine(root, "launch_gui.py");
        if (!File.Exists(gui))
        {
            Message("Missing launch_gui.py:\n" + gui);
            return 1;
        }

        var pythonw = FindPythonw();
        if (pythonw is null)
        {
            Message(
                "pythonw.exe not found in PATH / LocalAppData\\Programs\\Python.\n"
                    + "Install Python or run: python app.py"
            );
            return 1;
        }

        var psi = new ProcessStartInfo
        {
            FileName = pythonw,
            Arguments = Quote(gui),
            WorkingDirectory = root,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        // Child inherits nothing special; Python sets the same AUMID for the Tk window.
        try
        {
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            Message("Failed to start Bridge GUI:\n" + ex.Message);
            return 1;
        }

        return 0;
    }

    private static string? FindRepoRoot(string start)
    {
        var dir = new DirectoryInfo(start);
        for (var i = 0; i < 8 && dir is not null; i++)
        {
            var gui = Path.Combine(dir.FullName, "launch_gui.py");
            var app = Path.Combine(dir.FullName, "app.py");
            if (File.Exists(gui) && File.Exists(app))
                return dir.FullName;
            dir = dir.Parent;
        }
        return null;
    }

    private static string? FindPythonw()
    {
        var path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (var part in path.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var candidate = Path.Combine(part.Trim(), "pythonw.exe");
            if (File.Exists(candidate))
                return candidate;
        }

        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var pyRoot = Path.Combine(local, "Programs", "Python");
        if (!Directory.Exists(pyRoot))
            return null;
        foreach (
            var hit in Directory.EnumerateFiles(pyRoot, "pythonw.exe", SearchOption.AllDirectories)
        )
            return hit;
        return null;
    }

    private static string Quote(string path) => "\"" + path.Replace("\"", "\\\"") + "\"";

    private static void Message(string text)
    {
        try
        {
            // Avoid WinForms dependency — MessageBox via user32
            MessageBoxW(IntPtr.Zero, text, "ChatGPT Cursor Bridge", 0x00000010);
        }
        catch
        {
            Console.Error.WriteLine(text);
        }
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);
}
