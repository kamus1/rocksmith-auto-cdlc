using System;
using System.IO;
using System.Runtime.InteropServices.JavaScript;
using System.Runtime.Versioning;
using System.Threading.Tasks;

[assembly: SupportedOSPlatform("browser")]

/// RsBuild for JavaScript. The files go through the runtime's file system (Module.FS).
public static partial class Host
{
    static StringWriter output = new(), errors = new();

    public static void Main() { }

    /// Runs an RsBuild command and returns its exit code. Output() and Errors() return what it printed.
    [JSExport]
    public static async Task<int> Run(string[] args)
    {
        Console.SetOut(output = new StringWriter());
        Console.SetError(errors = new StringWriter());
        try { return await RsBuild.Program.run(args); }
        catch (Exception e)
        {
            errors.WriteLine(e);
            return 1;
        }
    }

    [JSExport]
    public static string Output() => output.ToString();

    [JSExport]
    public static string Errors() => errors.ToString();
}
