// PATH C# integration (.NET 8). Modeling remains in model.py; output is JSON.
using System;
using System.Diagnostics;
using System.ComponentModel;

if (args.Length < 2) {
    Console.Error.WriteLine("Usage: dotnet run -- PYTHON MODEL.py [model options]");
    return 64;
}
var start = new ProcessStartInfo(args[0]) { UseShellExecute = false };
foreach (var argument in args[1..]) start.ArgumentList.Add(argument);
try {
    using var child = Process.Start(start);
    if (child is null) return 70;
    child.WaitForExit();
    return child.ExitCode;
} catch (Exception error) when (error is Win32Exception or InvalidOperationException) {
    Console.Error.WriteLine("Could not start PATH Python model: " + error.Message);
    return 70;
}
