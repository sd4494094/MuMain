using System.Text.Json;

// An executable fixture verifies launch cwd, arguments, mutable files, exit codes
// and lifetime without starting the game in the HTTP/process regression suite.
var mode = args.Length == 0 ? "record" : args[0];
if (mode == "inspect")
{
    using var observed = System.Diagnostics.Process.GetProcessById(int.Parse(args[1]));
    Console.WriteLine(JsonSerializer.Serialize(new { pid = observed.Id, exited = observed.HasExited,
        ticks = observed.StartTime.ToUniversalTime().Ticks }));
    return 0;
}
if (mode == "write")
{
    File.WriteAllText("config.ini", args[1]);
    Directory.CreateDirectory("Data");
    File.WriteAllText("Data/Macro.txt", args[2]);
}
File.WriteAllText("observations.json", JsonSerializer.Serialize(new
{
    pid = Environment.ProcessId,
    cwd = Environment.CurrentDirectory,
    executable = Environment.ProcessPath,
    arguments = args,
    version = File.ReadAllText("version.txt"),
    config = File.ReadAllText("config.ini"),
    macro = File.ReadAllText("Data/Macro.txt"),
    overlay = Environment.GetEnvironmentVariable("MU_DATA_OVERLAY"),
    control = Environment.GetEnvironmentVariable("MU_CONTROL_SOCKET"),
}));
if (mode == "hold")
{
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
    File.WriteAllText("ready", "ready");
    while (!File.Exists("stop")) await Task.Delay(10, timeout.Token);
}
return mode == "exit" ? int.Parse(args[1]) : 0;
