using System;
using System.Diagnostics;
using System.IO;

namespace MirrorDroidLauncher {
    class Program {
        [STAThread]
        static void Main(string[] args) {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string targetExe = Path.Combine(baseDir, "dist", "MirrorDroid", "MirrorDroid.exe");

            if (!File.Exists(targetExe)) {
                return;
            }

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = targetExe;
            psi.WorkingDirectory = Path.GetDirectoryName(targetExe);
            psi.Arguments = string.Join(" ", args);
            psi.UseShellExecute = false;

            Process.Start(psi);
        }
    }
}
