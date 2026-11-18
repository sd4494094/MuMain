namespace MuMain.Tools.ClientUpdater;

using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

internal sealed record ReleaseManifest(int Format, string Version, string Platform, string EntryPoint, ReleaseFile[] Files)
{
    public const string StoredName = ".release.json";
    public const int MaximumBytes = 16 * 1024 * 1024;
    private const int MaximumFiles = 100_000;
    private const long MaximumPayloadBytes = 1L << 40;
    public static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectNullableAnnotations = true,
        RespectRequiredConstructorParameters = true,
        PropertyNameCaseInsensitive = false,
        WriteIndented = true,
    };

    public static ReleaseManifest Read(byte[] bytes)
    {
        if (bytes.Length > MaximumBytes) throw new InvalidDataException("Manifest is too large.");
        using var document = JsonDocument.Parse(bytes);
        RejectDuplicateKeys(document.RootElement);
        var manifest = JsonSerializer.Deserialize<ReleaseManifest>(bytes, JsonOptions)
            ?? throw new InvalidDataException("Manifest is missing.");
        manifest.Validate();
        return manifest;
    }

    private static void RejectDuplicateKeys(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Object)
        {
            var keys = new HashSet<string>(StringComparer.Ordinal);
            foreach (var property in element.EnumerateObject())
            {
                if (!keys.Add(property.Name)) throw new InvalidDataException("Duplicate JSON property.");
                RejectDuplicateKeys(property.Value);
            }
        }
        else if (element.ValueKind == JsonValueKind.Array)
        {
            foreach (var child in element.EnumerateArray()) RejectDuplicateKeys(child);
        }
    }

    private void Validate()
    {
        if (this.Format != 1 || !Regex.IsMatch(this.Version, "^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$"))
            throw new InvalidDataException("Unsupported manifest format or version.");
        if (this.Platform != RuntimeInformation.RuntimeIdentifier)
            throw new InvalidDataException("Release targets another platform.");
        if (this.Files.Length is 0 or > MaximumFiles)
            throw new InvalidDataException("Invalid release file count.");
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var sizes = new Dictionary<string, long>(StringComparer.Ordinal);
        long total = 0;
        foreach (var file in this.Files)
        {
            if (file is null) throw new InvalidDataException("Null release file.");
            SafePaths.ValidateRelative(file.Path);
            if (!paths.Add(file.Path) || file.Path.Split('/')[0].Equals(StoredName, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Duplicate or reserved release path.");
            Hashing.Validate(file.Sha256);
            if (file.Bytes < 0 || file.Bytes > MaximumPayloadBytes - total)
                throw new InvalidDataException("Invalid payload size.");
            total += file.Bytes;
            if (sizes.TryGetValue(file.Sha256, out var size) && size != file.Bytes)
                throw new InvalidDataException("Conflicting sizes for one object.");
            sizes[file.Sha256] = file.Bytes;
        }
        foreach (var path in paths)
        {
            var parent = Path.GetDirectoryName(path);
            while (!string.IsNullOrEmpty(parent))
            {
                if (paths.Contains(parent.Replace('\\', '/')))
                    throw new InvalidDataException("A release file is also a directory.");
                parent = Path.GetDirectoryName(parent);
            }
        }
        SafePaths.ValidateRelative(this.EntryPoint);
        var directories = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var file in this.Files)
        {
            var parent = Path.GetDirectoryName(file.Path);
            while (!string.IsNullOrEmpty(parent))
            {
                if (directories.TryGetValue(parent, out var spelling) && spelling != parent)
                    throw new InvalidDataException("Directory names differ only by case.");
                directories[parent] = parent;
                parent = Path.GetDirectoryName(parent);
            }
        }
        if (!this.Files.Any(f => f.Path == this.EntryPoint && f.Executable))
            throw new InvalidDataException("Entry point is missing or not executable.");
    }
}
