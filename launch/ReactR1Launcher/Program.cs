using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

/// <summary>
/// Tiny WinExe stub so Bridge React R1 can be pinned without becoming pythonw.
/// Starts launch_react_gui.py; AUMID must match Python SetCurrentProcessExplicitAppUserModelID.
/// </summary>
internal static class Program
{
    public const string AppUserModelId = "Yan.DS.BridgeReactR1Fixture";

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
        var root = FindRepoRoot(exeDir);
        if (root is null)
        {
            Message("Не найден корень Bridge React R1 (launch_react_gui.py).");
            return 1;
        }

        var gui = Path.Combine(root, "launch_react_gui.py");
        if (!File.Exists(gui))
        {
            Message("Не найден launch_react_gui.py:\n" + gui);
            return 1;
        }

        var pythonw = FindPythonw();
        if (pythonw is null)
        {
            Message(
                "pythonw.exe не найден в PATH / LocalAppData\\Programs\\Python.\n"
                    + "Установите Python 3.12+."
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
        try
        {
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            Message("Не удалось запустить Bridge React (тестовый):\n" + ex.Message);
            return 1;
        }

        return 0;
    }

    private static string? FindRepoRoot(string start)
    {
        var dir = new DirectoryInfo(start);
        for (var i = 0; i < 8 && dir is not null; i++)
        {
            var gui = Path.Combine(dir.FullName, "launch_react_gui.py");
            var fixture = Path.Combine(dir.FullName, "desktop_fixture_main.py");
            if (File.Exists(gui) && File.Exists(fixture))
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
            MessageBoxW(IntPtr.Zero, text, "Bridge — React (тестовый)", 0x00000010);
        }
        catch
        {
            Console.Error.WriteLine(text);
        }
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);
}
