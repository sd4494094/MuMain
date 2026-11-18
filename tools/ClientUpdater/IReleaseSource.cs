namespace MuMain.Tools.ClientUpdater;

internal interface IReleaseSource : IDisposable
{
    ValueTask<byte[]> ManifestAsync(CancellationToken cancellationToken);

    ValueTask<string> ObjectAsync(ReleaseFile file, string cache, CancellationToken cancellationToken);
}
