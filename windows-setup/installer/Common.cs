using System; using System.IO; using System.Reflection;
[assembly: AssemblyTitle("NEXUS Desktop 1.4.2 Direct Beta Setup")]
[assembly: AssemblyProduct("NEXUS Desktop")]
[assembly: AssemblyCopyright("Copyright © 2026 Dhergam Labib (Duxe30)")]
[assembly: AssemblyVersion("1.4.2.0")]
static class Common {
    public const string Name = "NEXUS 1.4.2 Direct Beta";
    public const string Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS-1.4.2-Direct-beta";
    public const string List = "installed-files.txt";
    public static string Desktop { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Name + ".lnk"); } }
    public static string Menu { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Name + ".lnk"); } }
    // Resolves a listed name and refuses anything outside the program folder.
    public static string Inside(string root, string name) {
        string full = Path.GetFullPath(Path.Combine(root, name.Replace('/', '\\')));
        if (!full.StartsWith(root.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException(name);
        return full;
    }
}
