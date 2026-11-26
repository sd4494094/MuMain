namespace MuMain.Tools.ClientUpdater;

internal sealed record ReleaseFile(string Path, long Bytes, string Sha256, bool Executable);
