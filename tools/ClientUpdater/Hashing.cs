namespace MuMain.Tools.ClientUpdater;

using System.Security.Cryptography;
using System.Text.RegularExpressions;

internal static class Hashing
{
    public static void Validate(string hash)
    {
        if (!Regex.IsMatch(hash, "^[0-9a-f]{64}$"))
            throw new InvalidDataException("SHA256 must be 64 lowercase hexadecimal characters.");
    }

    public static string Of(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    public static async ValueTask<bool> MatchesAsync(string path, ReleaseFile file, CancellationToken cancellationToken)
    {
        SafePaths.RejectLinks(path);
        if (!File.Exists(path) || new FileInfo(path).Length != file.Bytes) return false;
        await using var stream = File.OpenRead(path);
        var hash = await SHA256.HashDataAsync(stream, cancellationToken).ConfigureAwait(false);
        return Convert.ToHexStringLower(hash) == file.Sha256;
    }
}
