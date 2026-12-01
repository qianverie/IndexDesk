using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyTitle("IndexDesk")]
[assembly: AssemblyProduct("IndexDesk")]
[assembly: AssemblyDescription("本机文件库与快速启动台")]

internal static class Launcher
{
    // Quote a single Windows argv element, including trailing backslashes.
    private static string Quote(string value)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value)
        {
            if (c == '\\') { slashes++; continue; }
            result.Append('\\', c == '"' ? slashes * 2 + 1 : slashes);
            result.Append(c);
            slashes = 0;
        }
        return result.Append('\\', slashes * 2).Append('"').ToString();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        var root = AppDomain.CurrentDomain.BaseDirectory;
        try
        {
            var entry = Path.Combine(root, "app", "main.py");
            var python = Path.Combine(root, "runtime", "pythonw.exe");
            if (!File.Exists(entry) || !File.Exists(python))
                throw new FileNotFoundException("请完整解压 IndexDesk 压缩包，再打开 IndexDesk.exe。");
            var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "EverythingFileCatalog");
            var arguments = new[] { "-B", entry, "--session-hotkeys", "--data-dir", data }.Concat(args);
            var settings = new ProcessStartInfo(python, string.Join(" ", arguments.Select(Quote))) {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true
            };
            using (var child = Process.Start(settings)) { return child == null ? 1 : 0; }
        }
        catch (Exception error)
        {
            if (!args.Contains("--preload"))
                MessageBox.Show(error.Message, "IndexDesk", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
