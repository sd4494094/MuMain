namespace MuMain.Tools.ClientUpdater;

using System.Diagnostics;
using System.ComponentModel;
using System.Text.Json;

internal static class GameSession
{
    private const string LeaseName = "session.json";

    public static void EnsureInactive(string root)
    {
        var path = SafePaths.Under(root, LeaseName);
        if (!File.Exists(path)) return;
        var lease = JsonSerializer.Deserialize<SessionLease>(File.ReadAllBytes(path), ReleaseManifest.JsonOptions)
            ?? throw new InvalidDataException("Invalid game session record.");
        if (lease.Child is null || IsRunning(lease.Child))
            throw new IOException("A game session is active or its launch result is unknown; retained session.json for recovery.");
        File.Delete(path);
    }

    public static async ValueTask<int> RunAsync(string root, string directory, string entryPoint, string[] arguments, CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var startInfo = CreateStartInfo(directory, entryPoint, arguments);
        using var launcher = Process.GetCurrentProcess();
        var lease = new SessionLease(IdentityOf(launcher), null);
        AtomicJson.Write(root, LeaseName, ".session.tmp", lease);
        using var process = new Process { StartInfo = startInfo };
        var started = false;
        try
        {
            if (!process.Start()) throw new IOException("Could not start the selected client.");
            started = true;
            if (RunningIdentityOf(process) is { } child)
                AtomicJson.Write(root, LeaseName, ".session.tmp", lease with { Child = child });
            // Never release the installation lock while the game still runs,
            // including Ctrl+C or a session-record write failure in the launcher.
            await process.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false);
            return process.ExitCode;
        }
        finally
        {
            if (started && !process.HasExited)
                await process.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false);
            File.Delete(SafePaths.Under(root, LeaseName));
        }
    }

    private static ProcessStartInfo CreateStartInfo(string directory, string entryPoint, string[] arguments)
    {
        var info = new ProcessStartInfo(SafePaths.Under(directory, entryPoint))
        {
            WorkingDirectory = directory,
            UseShellExecute = false,
        };
        foreach (var argument in arguments) info.ArgumentList.Add(argument);
        // A released launch always uses its verified runtime, including Data.
        info.Environment.Remove("MU_DATA_OVERLAY");
        info.Environment.Remove("MU_CONTROL_SOCKET");
        return info;
    }

    private static ProcessIdentity IdentityOf(Process process)
    {
        if (OperatingSystem.IsLinux())
            return LinuxIdentityOf(process.Id) ?? throw new InvalidOperationException("Process has exited.");
        return new ProcessIdentity(process.Id, "time:" + process.StartTime.ToUniversalTime().Ticks);
    }

    private static ProcessIdentity? LinuxIdentityOf(int pid)
    {
        try
        {
            var stat = File.ReadAllText($"/proc/{pid}/stat");
            // comm is parenthesized and can itself contain spaces or ')'. Fields
            // after its final ')' begin with state (3); starttime is field 22.
            var fields = stat[(stat.LastIndexOf(')') + 2)..].Split(' ', StringSplitOptions.RemoveEmptyEntries);
            if (fields.Length <= 19) throw new InvalidDataException("Incomplete process identity.");
            if (fields[0] is "Z" or "X") return null;
            var boot = File.ReadAllText("/proc/sys/kernel/random/boot_id").Trim();
            // Process.StartTime reconstructs wall time on Linux. Separate .NET
            // processes can disagree by a few ticks, so use the kernel value.
            return new ProcessIdentity(pid, "linux:" + boot + ":" + fields[19]);
        }
        catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException) { return null; }
    }

    private static ProcessIdentity? RunningIdentityOf(Process process)
    {
        try
        {
            if (OperatingSystem.IsLinux()) return LinuxIdentityOf(process.Id);
            return process.HasExited ? null : IdentityOf(process);
        }
        catch (Exception ex) when ((ex is InvalidOperationException or Win32Exception) && process.HasExited) { return null; }
    }

    private static bool IsRunning(ProcessIdentity identity)
    {
        try
        {
            using var process = Process.GetProcessById(identity.Pid);
            return RunningIdentityOf(process) == identity;
        }
        catch (Exception ex) when (ex is ArgumentException or InvalidOperationException) { return false; }
    }

    private sealed record ProcessIdentity(int Pid, string StartToken);
    private sealed record SessionLease(ProcessIdentity Launcher, ProcessIdentity? Child);
}
