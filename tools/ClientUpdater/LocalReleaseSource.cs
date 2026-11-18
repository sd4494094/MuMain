namespace MuMain.Tools.ClientUpdater;

internal sealed class LocalReleaseSource : IReleaseSource
{
    private readonly string _directory;

    public LocalReleaseSource(string directory, string installation)
    {
        this._directory = Path.GetFullPath(directory);
        SafePaths.RejectLinks(this._directory);
        SafePaths.RequireSeparateDirectories(this._directory, Path.GetFullPath(installation));
        if (!Directory.Exists(this._directory)) throw new DirectoryNotFoundException("Local feed is missing.");
    }

    public async ValueTask<byte[]> ManifestAsync(CancellationToken cancellationToken)
    {
        var path = SafePaths.Under(this._directory, "manifest.json");
        await using var input = File.OpenRead(path);
        if (input.Length > ReleaseManifest.MaximumBytes) throw new InvalidDataException("Manifest is too large.");
        var bytes = new byte[(int)input.Length];
        await input.ReadExactlyAsync(bytes, cancellationToken).ConfigureAwait(false);
        if (input.ReadByte() != -1) throw new InvalidDataException("Manifest changed while reading.");
        return bytes;
    }

    public async ValueTask<string> ObjectAsync(ReleaseFile file, string cache, CancellationToken cancellationToken)
    {
        var path = SafePaths.Under(this._directory, "objects/" + file.Sha256);
        if (!await Hashing.MatchesAsync(path, file, cancellationToken).ConfigureAwait(false))
            throw new InvalidDataException("Local object is missing or its checksum does not match.");
        return path;
    }

    public void Dispose() { }
}
