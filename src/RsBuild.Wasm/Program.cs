using System;
using System.IO;
using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using System.Threading.Tasks;

[assembly: SupportedOSPlatform("browser")]

public static partial class Host
{
    public static void Main() { }

    [JSExport]
    public static void WriteFile(string path, byte[] data)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllBytes(path, data);
    }

    [JSExport]
    public static byte[] ReadFile(string path) => File.ReadAllBytes(path);

    /// Runs an RsBuild command. Its messages go to the console.
    [JSExport]
    public static async Task<int> Run(string[] args)
    {
        try { return await RsBuild.Program.run(args); }
        catch (Exception e) { Console.WriteLine("EXCEPTION " + e); return -1; }
    }
}
