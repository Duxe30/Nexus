// Removes only the files the installer listed. Transfers and saved parts elsewhere are untouched.
using System; using System.Diagnostics; using System.IO; using System.Linq; using System.Threading; using System.Windows.Forms; using Microsoft.Win32;
static class Uninstall {
    [STAThread] static int Main(string[] args) {
        bool silent = args.Contains("/S"); string self = Application.ExecutablePath, from = args.FirstOrDefault(a => a.StartsWith("/FROM="));
        if (from == null) {
            if (!silent && MessageBox.Show("إزالة NEXUS 1.4.2 من هذا الحساب؟ ملفاتك المستلمة لا تُحذف.", "NEXUS", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2, MessageBoxOptions.RtlReading | MessageBoxOptions.RightAlign) != DialogResult.Yes) return 0;
            // A running program cannot delete itself, so a temporary copy does the work.
            string copy = Path.Combine(Path.GetTempPath(), "nexus-uninstall-" + Guid.NewGuid().ToString("N") + ".exe"); File.Copy(self, copy);
            Process.Start(new ProcessStartInfo(copy, "\"/FROM=" + Path.GetDirectoryName(self) + "\"" + (silent ? " /S" : "")) { UseShellExecute = false }); return 0;
        }
        string root = Path.GetFullPath(from.Substring(6)), list = Path.Combine(root, Common.List); Thread.Sleep(700);
        try {
            var names = File.ReadAllLines(list).Concat(new[] { "Uninstall.exe" }).ToArray();
            foreach (string n in names) { string p = Common.Inside(root, n); if (File.Exists(p)) File.Delete(p); }
            foreach (string d in names.Select(n => Path.GetDirectoryName(Common.Inside(root, n))).SelectMany(d => Parents(d, root)).Distinct().OrderByDescending(d => d.Length))
                if (Directory.Exists(d) && !Directory.EnumerateFileSystemEntries(d).Any()) Directory.Delete(d);
            File.Delete(list);
            if (!Directory.EnumerateFileSystemEntries(root).Any()) Directory.Delete(root);
            using (var k = Registry.CurrentUser.OpenSubKey(Common.Key)) {
                // Leave shortcuts alone when this copy is not the registered installation.
                if (k != null && string.Equals((string)k.GetValue("InstallLocation"), root, StringComparison.OrdinalIgnoreCase)) {
                    File.Delete(Common.Desktop); File.Delete(Common.Menu); Registry.CurrentUser.DeleteSubKeyTree(Common.Key, false);
                }
            }
            if (!silent) MessageBox.Show("تمت إزالة NEXUS.", "NEXUS"); return 0;
        } catch (Exception x) {
            if (!silent) MessageBox.Show("أغلق NEXUS ثم أعد المحاولة.\n" + x.Message, "NEXUS"); return 1;
        }
    }
    static System.Collections.Generic.IEnumerable<string> Parents(string d, string root) {
        while (d.Length > root.TrimEnd('\\').Length) { yield return d; d = Path.GetDirectoryName(d); }
    }
}
