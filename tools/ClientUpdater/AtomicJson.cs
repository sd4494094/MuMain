namespace MuMain.Tools.ClientUpdater;

using System.Text.Json;

internal static class AtomicJson
{
    public static void Write<T>(string root, string name, string temporaryName, T value)
    {
        var target = SafePaths.Under(root, name);
        var temporary = SafePaths.Under(root, temporaryName);
        using (var stream = new FileStream(temporary, FileMode.Create, FileAccess.Write, FileShare.None, 4096, FileOptions.WriteThrough))
        {
            JsonSerializer.Serialize(stream, value, ReleaseManifest.JsonOptions);
            stream.Flush(true);
        }
        File.Move(temporary, target, true);
    }
}
