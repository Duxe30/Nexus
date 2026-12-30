// Per-user installer. Options: /S silent, /D=<folder>, /FILESONLY no shortcuts or registry entry.
using System; using System.Collections.Generic; using System.Diagnostics; using System.Drawing; using System.IO;
using System.IO.Compression; using System.Reflection; using System.Threading; using System.Windows.Forms; using Microsoft.Win32;
class Setup : Form {
    static string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\NEXUS Desktop\1.4.2-Direct-beta");
    static bool filesOnly;
    ProgressBar bar = new ProgressBar(); Label text = new Label(); Button go = new Button(); CheckBox run = new CheckBox(); bool done, busy;
    static void Install(Action<int> step) {
        dir = Path.GetFullPath(dir); Directory.CreateDirectory(dir);
        var names = new List<string>(); var self = Assembly.GetExecutingAssembly();
        using (var zip = new ZipArchive(self.GetManifestResourceStream("payload"), ZipArchiveMode.Read)) {
            int i = 0;
            foreach (var e in zip.Entries) {
                string target = Common.Inside(dir, e.FullName);
                Directory.CreateDirectory(Path.GetDirectoryName(target)); e.ExtractToFile(target, true);
                names.Add(e.FullName); step(++i * 100 / zip.Entries.Count);
            }
        }
        using (var from = self.GetManifestResourceStream("uninstall")) using (var to = File.Create(Path.Combine(dir, "Uninstall.exe"))) from.CopyTo(to);
        File.WriteAllLines(Path.Combine(dir, Common.List), names);
        if (filesOnly) return;
        foreach (string link in new[] { Common.Desktop, Common.Menu }) {
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
            dynamic s = shell.CreateShortcut(link); s.TargetPath = Path.Combine(dir, "Nexus.exe"); s.WorkingDirectory = dir; s.Save();
        }
        using (var k = Registry.CurrentUser.CreateSubKey(Common.Key)) {
            k.SetValue("DisplayName", "NEXUS Desktop 1.4.2 Direct Beta"); k.SetValue("DisplayVersion", "1.4.2 Direct Beta");
            k.SetValue("Publisher", "Dhergam Labib (Duxe30)"); k.SetValue("DisplayIcon", Path.Combine(dir, "Nexus.ico"));
            k.SetValue("InstallLocation", dir); k.SetValue("UninstallString", "\"" + Path.Combine(dir, "Uninstall.exe") + "\"");
            k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1);
        }
    }
    Setup() {
        Text = "تثبيت NEXUS 1.4.2"; Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); Font = new Font("Segoe UI", 10);
        AutoScaleDimensions = new SizeF(96, 96); AutoScaleMode = AutoScaleMode.Dpi;
        RightToLeft = RightToLeft.Yes; RightToLeftLayout = true; FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen; ClientSize = new Size(500, 235); BackColor = Color.White;
        var head = new Label { Text = "NEXUS 1.4.2 Direct", Font = new Font("Segoe UI", 16, FontStyle.Bold), Location = new Point(24, 18), Size = new Size(450, 38) };
        text.Text = "يُثبّت البرنامج لحسابك فقط ولا يحتاج صلاحيات مدير.\nثبّت نفس الإصدار على الجهازين."; text.Location = new Point(24, 62); text.Size = new Size(450, 62);
        bar.Location = new Point(26, 132); bar.Size = new Size(448, 14); bar.Visible = false;
        run.Text = "تشغيل NEXUS"; run.Checked = true; run.Visible = false; run.Location = new Point(26, 152); run.Size = new Size(300, 28);
        go.Text = "تثبيت"; go.Location = new Point(24, 186); go.Size = new Size(120, 34); go.Click += Click_;
        Controls.AddRange(new Control[] { head, text, bar, run, go }); AcceptButton = go;
        FormClosing += (s, e) => { if (busy) e.Cancel = true; };
    }
    void Click_(object s, EventArgs e) {
        if (done) { if (run.Checked) Process.Start(new ProcessStartInfo(Path.Combine(dir, "Nexus.exe")) { WorkingDirectory = dir }); Close(); return; }
        busy = true; go.Enabled = false; bar.Visible = true; text.Text = "جاري التثبيت…";
        new Thread(() => {
            string problem = null;
            try { Install(n => BeginInvoke((Action)(() => bar.Value = n))); } catch (Exception x) { problem = x.Message; }
            BeginInvoke((Action)(() => {
                busy = false; go.Enabled = true;
                if (problem == null) { done = true; run.Visible = true; text.Text = "اكتمل التثبيت."; go.Text = "إنهاء"; }
                else { text.Text = "تعذّر التثبيت. أغلق NEXUS إذا كان مفتوحاً ثم أعد المحاولة.\n" + problem; go.Text = "إعادة المحاولة"; }
            }));
        }).Start();
    }
    [STAThread] static int Main(string[] args) {
        bool silent = false;
        foreach (string a in args) {
            if (a == "/S") silent = true; else if (a == "/FILESONLY") filesOnly = true; else if (a.StartsWith("/D=")) dir = a.Substring(3);
        }
        if (silent) { try { Install(n => { }); return 0; } catch (Exception x) { Console.Error.WriteLine(x.Message); return 1; } }
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false); Application.Run(new Setup()); return 0;
    }
}
