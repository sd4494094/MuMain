namespace MuMain.Tools.ClientUpdater;

using System.Text.RegularExpressions;

internal static class SafePaths
{
    public static void RequireSeparateDirectories(string first, string second)
    {
        var comparison = OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
        first = Path.TrimEndingDirectorySeparator(first);
        second = Path.TrimEndingDirectorySeparator(second);
        var firstPrefix = Path.EndsInDirectorySeparator(first) ? first : first + Path.DirectorySeparatorChar;
        var secondPrefix = Path.EndsInDirectorySeparator(second) ? second : second + Path.DirectorySeparatorChar;
        if (first.Equals(second, comparison) || first.StartsWith(secondPrefix, comparison) || second.StartsWith(firstPrefix, comparison))
            throw new InvalidDataException("The local feed and installation directories must not overlap.");
    }

    public static void ValidateRelative(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length > 240 || value.Contains('\\'))
            throw new InvalidDataException("Invalid portable release path.");
        foreach (var part in value.Split('/'))
        {
            if (part is "" or "." or ".." || part.EndsWith(' ') || part.EndsWith('.')
                || part.Any(c => c < ' ' || "<>:\"|?*".Contains(c))
                || Regex.IsMatch(part, "^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\\.|$)", RegexOptions.IgnoreCase))
                throw new InvalidDataException("Unsafe portable release path.");
        }
    }

    public static string Under(string root, string relative)
    {
        ValidateRelative(relative);
        var path = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
        RejectLinks(path);
        return path;
    }

    public static void RejectLinks(string path)
    {
        for (var current = Path.GetFullPath(path); !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
        {
            // LinkTarget also detects dangling links, for which Exists returns false.
            if (new FileInfo(current).LinkTarget is not null
                || new DirectoryInfo(current).LinkTarget is not null
                || ((File.Exists(current) || Directory.Exists(current))
                    && (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0))
                throw new InvalidDataException("Managed paths must not contain symbolic links or reparse points.");
        }
    }

    public static IEnumerable<string> FilesWithoutLinks(string directory)
    {
        RejectLinks(directory);
        var pending = new Stack<string>();
        pending.Push(directory);
        while (pending.TryPop(out var parent))
        {
            foreach (var entry in Directory.EnumerateFileSystemEntries(parent))
            {
                RejectLinks(entry);
                if (Directory.Exists(entry)) pending.Push(entry);
                else yield return entry;
            }
        }
    }
}
