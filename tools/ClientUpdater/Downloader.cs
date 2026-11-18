namespace MuMain.Tools.ClientUpdater;

using System.Net;
using System.Net.Http.Headers;

internal sealed class Downloader : IReleaseSource
{
    private const int Attempts = 3;
    private const int BufferSize = 64 * 1024;
    private static readonly TimeSpan RequestTimeout = TimeSpan.FromMinutes(5);
    private readonly HttpClient _client = new(new HttpClientHandler { AllowAutoRedirect = false });
    private readonly Uri _manifestUri;

    public Downloader(Uri manifestUri)
    {
        this._manifestUri = manifestUri;
        this._client.DefaultRequestHeaders.AcceptEncoding.ParseAdd("identity");
    }

    public static Uri ValidateUri(string value)
    {
        if (!Uri.TryCreate(value, UriKind.Absolute, out var uri) || uri.UserInfo.Length != 0
            || uri.Query.Length != 0 || uri.Fragment.Length != 0
            || (uri.Scheme != "https" && !(uri.Scheme == "http" && uri.IsLoopback)))
            throw new InvalidDataException("Use HTTPS without credentials/query, or loopback HTTP for local testing.");
        return uri;
    }

    public async ValueTask<byte[]> ManifestAsync(CancellationToken cancellationToken)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        timeout.CancelAfter(RequestTimeout);
        using var response = await this._client.GetAsync(this._manifestUri, HttpCompletionOption.ResponseHeadersRead, timeout.Token).ConfigureAwait(false);
        RequireOk(response);
        await using var input = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
        using var output = new MemoryStream();
        await CopyBoundedAsync(input, output, ReleaseManifest.MaximumBytes, false, timeout.Token).ConfigureAwait(false);
        return output.ToArray();
    }

    public async ValueTask<string> ObjectAsync(ReleaseFile file, string cache, CancellationToken cancellationToken)
    {
        var complete = SafePaths.Under(cache, file.Sha256);
        if (await Hashing.MatchesAsync(complete, file, cancellationToken).ConfigureAwait(false)) return complete;
        var partial = SafePaths.Under(cache, file.Sha256 + ".part");
        for (var attempt = 1; ; attempt++)
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(RequestTimeout);
            try
            {
                await this.DownloadObjectAsync(new Uri(this._manifestUri, "objects/" + file.Sha256), partial, file, timeout.Token).ConfigureAwait(false);
                File.Move(partial, complete, true);
                return complete;
            }
            catch (Exception ex) when (attempt < Attempts && !cancellationToken.IsCancellationRequested
                && ex is IOException or HttpRequestException or OperationCanceledException)
            {
                Console.WriteLine($"retry {attempt}");
                await Task.Delay(TimeSpan.FromMilliseconds(250 * attempt), cancellationToken).ConfigureAwait(false);
            }
        }
    }

    private async ValueTask DownloadObjectAsync(Uri uri, string partial, ReleaseFile file, CancellationToken cancellationToken)
    {
        if (await Hashing.MatchesAsync(partial, file, cancellationToken).ConfigureAwait(false)) return;
        var offset = File.Exists(partial) ? new FileInfo(partial).Length : 0;
        if (offset >= file.Bytes) { File.Delete(partial); offset = 0; }
        using var request = new HttpRequestMessage(HttpMethod.Get, uri);
        if (offset > 0) request.Headers.Range = new RangeHeaderValue(offset, null);
        using var response = await this._client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken).ConfigureAwait(false);
        if (response.Content.Headers.ContentEncoding.Any()) throw new InvalidDataException("Encoded objects are not supported.");
        if (response.StatusCode == HttpStatusCode.PartialContent)
        {
            var range = response.Content.Headers.ContentRange;
            if (range?.Unit != "bytes" || range.From != offset || range.To != file.Bytes - 1 || range.Length != file.Bytes)
                throw new InvalidDataException("Invalid resumed response range.");
        }
        else
        {
            RequireOk(response);
            offset = 0; // A server may ignore Range: replace rather than append its full response.
        }
        if (response.Content.Headers.ContentLength is { } length && length != file.Bytes - offset)
            throw new InvalidDataException("Object length does not match the manifest.");
        Console.WriteLine($"download {file.Sha256} offset={offset}");
        await WriteObjectAsync(response, partial, file.Bytes, offset, cancellationToken).ConfigureAwait(false);
        if (!await Hashing.MatchesAsync(partial, file, cancellationToken).ConfigureAwait(false))
        {
            File.Delete(partial);
            throw new InvalidDataException("Object checksum mismatch.");
        }
    }

    private static async ValueTask WriteObjectAsync(HttpResponseMessage response, string path, long size, long offset, CancellationToken cancellationToken)
    {
        await using var output = new FileStream(path, offset == 0 ? FileMode.Create : FileMode.Append, FileAccess.Write, FileShare.None);
        await using var input = await response.Content.ReadAsStreamAsync(cancellationToken).ConfigureAwait(false);
        await CopyBoundedAsync(input, output, size - offset, true, cancellationToken).ConfigureAwait(false);
        await output.FlushAsync(cancellationToken).ConfigureAwait(false);
        output.Flush(true);
    }

    private static async ValueTask CopyBoundedAsync(Stream input, Stream output, long limit, bool exact, CancellationToken cancellationToken)
    {
        var buffer = new byte[BufferSize];
        long total = 0;
        int count;
        while ((count = await input.ReadAsync(buffer, cancellationToken).ConfigureAwait(false)) != 0)
        {
            if (count > limit - total) throw new InvalidDataException("Response exceeds its allowed size.");
            await output.WriteAsync(buffer.AsMemory(0, count), cancellationToken).ConfigureAwait(false);
            total += count;
        }
        if (exact && total != limit) throw new IOException("Response ended before the object was complete.");
    }

    private static void RequireOk(HttpResponseMessage response)
    {
        if (response.StatusCode == HttpStatusCode.OK) return;
        // Deliberately omit the request URI, which could expose deployment details.
        throw new HttpRequestException($"Unexpected HTTP status {(int)response.StatusCode}.", null, response.StatusCode);
    }

    public void Dispose() => this._client.Dispose();
}
