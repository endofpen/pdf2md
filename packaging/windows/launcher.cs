// pdf2md.exe: startet pdf2md ohne Konsolenfenster (python\pythonw.exe -m app.tray) und beendet sich.
//
// Gebaut von scripts/build_offline.py mit dem C#-Compiler, der jedem Windows beiliegt
// (.NET Framework 4, csc.exe); das Icon kommt aus pdf2md.ico.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("pdf2md")]
[assembly: AssemblyProduct("pdf2md")]
[assembly: AssemblyDescription("Dokumente zu Markdown für lokale LLMs")]

static class Launcher
{
    [STAThread]
    static int Main()
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(dir, "python", "pythonw.exe");
        if (!File.Exists(python))
        {
            MessageBox.Show("python\\pythonw.exe fehlt neben pdf2md.exe.\n\nBitte das Paket vollständig entpacken oder neu installieren.",
                            "pdf2md", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        var start = new ProcessStartInfo(python, "-m app.tray")
        {
            WorkingDirectory = dir,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        start.EnvironmentVariables["PYTHONUTF8"] = "1";
        try
        {
            Process.Start(start);
        }
        catch (Exception e)
        {
            MessageBox.Show("pdf2md konnte nicht gestartet werden:\n" + e.Message, "pdf2md",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }
}
