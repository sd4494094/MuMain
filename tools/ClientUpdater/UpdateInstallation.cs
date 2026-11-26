namespace MuMain.Tools.ClientUpdater;

using System.Text.Json;

internal sealed class UpdateInstallation : IDisposable
{
    private const string StateName = "current.json";
    private readonly string _root;
    private readonly FileStream _lock;

    public UpdateInstallation(string root)
    {
        this._root = Path.GetFullPath(root);
        SafePaths.RejectLinks(this._root);
        Directory.CreateDirectory(this._root);
        this._lock = new FileStream(SafePaths.Under(this._root, ".update.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
        try { GameSession.EnsureInactive(this._root); }
        catch { this._lock.Dispose(); throw; }
    }

    public InstallationState? ReadState()
    {
        var path = SafePaths.Under(this._root, StateName);
        return File.Exists(path) ? JsonSerializer.Deserialize<InstallationState>(File.ReadAllBytes(path), ReleaseManifest.JsonOptions)
            ?? throw new InvalidDataException("Invalid installation state.") : null;
    }

    public async ValueTask<InstallationState> InstallAsync(IReleaseSource source, string expectedHash, CancellationToken cancellationToken)
    {
        var bytes = await source.ManifestAsync(cancellationToken).ConfigureAwait(false);
        if (Hashing.Of(bytes) != expectedHash) throw new InvalidDataException("Manifest checksum mismatch.");
        var manifest = ReleaseManifest.Read(bytes);
        var release = new InstalledRelease(manifest.Version, expectedHash);
        var state = this.ReadState();
        var destination = this.ReleasePath(release);
        if (!Directory.Exists(destination))
            await this.PrepareAsync(source, bytes, manifest, destination, cancellationToken).ConfigureAwait(false);
        await this.VerifyAsync(release, cancellationToken).ConfigureAwait(false);
        if (state?.Current == release) return state;
        var next = new InstallationState(release, state?.Current);
        this.WriteState(next);
        return next;
    }

    public async ValueTask<InstallationState> RollbackAsync(CancellationToken cancellationToken)
    {
        var state = this.ReadState() ?? throw new InvalidDataException("No installed version.");
        if (state.Previous is not { } previous) throw new InvalidDataException("No previous version.");
        await this.VerifyAsync(previous, cancellationToken).ConfigureAwait(false);
        var next = new InstallationState(previous, state.Current);
        this.WriteState(next);
        return next;
    }

    public async ValueTask VerifyAsync(InstalledRelease release, CancellationToken cancellationToken)
        => _ = await this.ReadVerifiedReleaseAsync(release, cancellationToken).ConfigureAwait(false);

    private async ValueTask<(string Directory, ReleaseManifest Manifest)> ReadVerifiedReleaseAsync(InstalledRelease release, CancellationToken cancellationToken)
    {
        var directory = this.ReleasePath(release);
        var path = SafePaths.Under(directory, ReleaseManifest.StoredName);
        var bytes = await File.ReadAllBytesAsync(path, cancellationToken).ConfigureAwait(false);
        if (Hashing.Of(bytes) != release.ManifestSha256) throw new InvalidDataException("Installed manifest was modified.");
        var manifest = ReleaseManifest.Read(bytes);
        if (manifest.Version != release.Version) throw new InvalidDataException("Installed version does not match its manifest.");
        await VerifyFilesAsync(directory, manifest, cancellationToken).ConfigureAwait(false);
        return (directory, manifest);
    }

    public async ValueTask<RuntimeState> PrepareRuntimeAsync(CancellationToken cancellationToken)
    {
        var state = this.ReadState() ?? throw new InvalidDataException("No installed version.");
        var (directory, manifest) = await this.ReadVerifiedReleaseAsync(state.Current, cancellationToken).ConfigureAwait(false);
        return await new RuntimeWorkspace(this._root).PrepareAsync(state.Current, directory, manifest, cancellationToken).ConfigureAwait(false);
    }

    public async ValueTask<int> LaunchAsync(string[] arguments, CancellationToken cancellationToken)
    {
        var state = this.ReadState() ?? throw new InvalidDataException("No installed version.");
        var (directory, manifest) = await this.ReadVerifiedReleaseAsync(state.Current, cancellationToken).ConfigureAwait(false);
        var workspace = new RuntimeWorkspace(this._root);
        var runtime = await workspace.PrepareAsync(state.Current, directory, manifest, cancellationToken).ConfigureAwait(false);
        return await GameSession.RunAsync(this._root, workspace.PathOf(runtime), manifest.EntryPoint, arguments, cancellationToken).ConfigureAwait(false);
    }

    private async ValueTask PrepareAsync(IReleaseSource source, byte[] bytes, ReleaseManifest manifest, string destination, CancellationToken cancellationToken)
    {
        var cache = SafePaths.Under(this._root, "downloads");
        var stage = SafePaths.Under(this._root, "staging/" + Hashing.Of(bytes));
        Directory.CreateDirectory(cache);
        Directory.CreateDirectory(stage);
        foreach (var file in manifest.Files)
        {
            var target = SafePaths.Under(stage, file.Path);
            if (!await Hashing.MatchesAsync(target, file, cancellationToken).ConfigureAwait(false))
            {
                var cached = await source.ObjectAsync(file, cache, cancellationToken).ConfigureAwait(false);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Copy(cached, target, true);
            }
            if (!OperatingSystem.IsWindows())
            {
                var mode = UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.GroupRead | UnixFileMode.OtherRead;
                if (file.Executable) mode |= UnixFileMode.UserExecute | UnixFileMode.GroupExecute | UnixFileMode.OtherExecute;
                File.SetUnixFileMode(target, mode);
            }
        }
        var stored = SafePaths.Under(stage, ReleaseManifest.StoredName);
        await File.WriteAllBytesAsync(stored, bytes, cancellationToken).ConfigureAwait(false);
        await VerifyFilesAsync(stage, manifest, cancellationToken).ConfigureAwait(false);
        Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
        Directory.Move(stage, destination);
    }

    private static async ValueTask VerifyFilesAsync(string directory, ReleaseManifest manifest, CancellationToken cancellationToken)
    {
        var expected = manifest.Files.Select(f => f.Path).Append(ReleaseManifest.StoredName).ToHashSet(StringComparer.Ordinal);
        foreach (var entry in SafePaths.FilesWithoutLinks(directory))
        {
            if (!expected.Remove(Path.GetRelativePath(directory, entry).Replace('\\', '/')))
                throw new InvalidDataException("Unexpected file in installed release.");
        }
        if (expected.Count != 0) throw new InvalidDataException("Installed release is incomplete.");
        foreach (var file in manifest.Files)
        {
            var path = SafePaths.Under(directory, file.Path);
            if (!await Hashing.MatchesAsync(path, file, cancellationToken).ConfigureAwait(false))
                throw new InvalidDataException("Installed file checksum mismatch.");
            if (!OperatingSystem.IsWindows() && file.Executable && (File.GetUnixFileMode(path) & UnixFileMode.UserExecute) == 0)
                throw new InvalidDataException("Installed entry point is not executable.");
        }
    }

    private string ReleasePath(InstalledRelease release)
    {
        Hashing.Validate(release.ManifestSha256);
        SafePaths.ValidateRelative(release.Version);
        return SafePaths.Under(this._root, "releases/" + release.Version + "-" + release.ManifestSha256);
    }

    private void WriteState(InstallationState state)
        => AtomicJson.Write(this._root, StateName, ".current.tmp", state);

    public void Dispose() => this._lock.Dispose();
}
