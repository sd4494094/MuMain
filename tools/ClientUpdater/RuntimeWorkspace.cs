namespace MuMain.Tools.ClientUpdater;

using System.Text.Json;

internal sealed class RuntimeWorkspace(string root)
{
    private const string StateName = "runtime.json";
    private const string ConfigName = "config.ini";
    private const string ConfigTemplate = "config.ini.template";
    private static readonly string[] UserFiles = [ConfigName, "Data/Macro.txt"];

    public string PathOf(RuntimeState state)
    {
        if (!Guid.TryParseExact(state.Directory, "N", out _))
            throw new InvalidDataException("Invalid runtime directory identity.");
        return SafePaths.Under(root, "runs/" + state.Directory);
    }

    public async ValueTask<RuntimeState> PrepareAsync(InstalledRelease release, string source, ReleaseManifest manifest, CancellationToken cancellationToken)
    {
        var previous = this.ReadState();
        if (previous?.Release == release)
        {
            await VerifyPayloadAsync(this.PathOf(previous), manifest, cancellationToken).ConfigureAwait(false);
            SeedConfiguration(this.PathOf(previous));
            return previous;
        }
        var next = new RuntimeState(Guid.NewGuid().ToString("N"), release);
        var target = this.PathOf(next);
        CreatePrivateDirectory(SafePaths.Under(root, "runs"));
        CreatePrivateDirectory(target);
        await CopyPayloadAsync(source, target, manifest, cancellationToken).ConfigureAwait(false);
        if (previous is not null) this.CopyUserFiles(previous, target);
        SeedConfiguration(target);
        await VerifyPayloadAsync(target, manifest, cancellationToken).ConfigureAwait(false);
        cancellationToken.ThrowIfCancellationRequested();
        AtomicJson.Write(root, StateName, ".runtime.tmp", next);
        return next;
    }

    private RuntimeState? ReadState()
    {
        var path = SafePaths.Under(root, StateName);
        if (!File.Exists(path)) return null;
        return JsonSerializer.Deserialize<RuntimeState>(File.ReadAllBytes(path), ReleaseManifest.JsonOptions)
            ?? throw new InvalidDataException("Invalid runtime state.");
    }

    private static async ValueTask CopyPayloadAsync(string source, string target, ReleaseManifest manifest, CancellationToken cancellationToken)
    {
        foreach (var file in manifest.Files)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var destination = SafePaths.Under(target, file.Path);
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            await using (var input = File.OpenRead(SafePaths.Under(source, file.Path)))
            await using (var output = new FileStream(destination, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                await input.CopyToAsync(output, cancellationToken).ConfigureAwait(false);
            }
            if (!OperatingSystem.IsWindows())
            {
                var mode = UnixFileMode.UserRead | UnixFileMode.UserWrite;
                if (file.Executable) mode |= UnixFileMode.UserExecute;
                File.SetUnixFileMode(destination, mode);
            }
        }
    }

    private void CopyUserFiles(RuntimeState previous, string target)
    {
        var source = this.PathOf(previous);
        if (!Directory.Exists(source)) throw new InvalidDataException("Previous runtime is missing; user settings were not discarded.");
        foreach (var name in UserFiles)
        {
            var path = SafePaths.Under(source, name);
            if (!File.Exists(path)) continue;
            var destination = SafePaths.Under(target, name);
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.Copy(path, destination, true);
            MakePrivateFile(destination);
        }
    }

    private static void SeedConfiguration(string directory)
    {
        var config = SafePaths.Under(directory, ConfigName);
        var template = SafePaths.Under(directory, ConfigTemplate);
        if (!File.Exists(config) && File.Exists(template)) File.Copy(template, config);
        if (File.Exists(config)) MakePrivateFile(config);
    }

    private static async ValueTask VerifyPayloadAsync(string directory, ReleaseManifest manifest, CancellationToken cancellationToken)
    {
        // Logs and caches belong to this run only. Reject links before traversing
        // them, and verify every immutable package file again before executing.
        foreach (var _ in SafePaths.FilesWithoutLinks(directory)) cancellationToken.ThrowIfCancellationRequested();
        foreach (var file in manifest.Files)
        {
            if (UserFiles.Contains(file.Path, StringComparer.OrdinalIgnoreCase) && file.Path != manifest.EntryPoint) continue;
            var path = SafePaths.Under(directory, file.Path);
            if (!await Hashing.MatchesAsync(path, file, cancellationToken).ConfigureAwait(false))
                throw new InvalidDataException("Runtime payload was modified; retained the run for inspection.");
            if (!OperatingSystem.IsWindows() && file.Executable && (File.GetUnixFileMode(path) & UnixFileMode.UserExecute) == 0)
                throw new InvalidDataException("Runtime entry point is not executable.");
        }
    }

    private static void MakePrivateFile(string path)
    {
        if (!OperatingSystem.IsWindows()) File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
    }

    private static void CreatePrivateDirectory(string path)
    {
        if (OperatingSystem.IsWindows()) Directory.CreateDirectory(path);
        else Directory.CreateDirectory(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
    }
}
