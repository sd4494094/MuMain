namespace MuMain.Tools.ClientUpdater;

internal sealed record InstallationState(InstalledRelease Current, InstalledRelease? Previous);

internal sealed record InstalledRelease(string Version, string ManifestSha256);
