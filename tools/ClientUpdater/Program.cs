namespace MuMain.Tools.ClientUpdater;

using System.Text.Json;
using System.ComponentModel;

internal static class Program
{
    private const string Usage = "ClientUpdater install ROOT MANIFEST_URL MANIFEST_SHA256 | install-local ROOT FEED_DIRECTORY MANIFEST_SHA256 | verify ROOT | status ROOT | rollback ROOT | prepare ROOT | launch ROOT [-- CLIENT_ARGUMENTS...]";

    public static async Task<int> Main(string[] args)
    {
        using var cancellation = new CancellationTokenSource();
        Console.CancelKeyPress += (_, e) => { e.Cancel = true; cancellation.Cancel(); };
        try
        {
            ValidateArguments(args);
            using var source = CreateSource(args);
            using var installation = new UpdateInstallation(args[1]);
            if (args[0] == "launch")
                return await installation.LaunchAsync(args.Length > 2 ? args[3..] : [], cancellation.Token).ConfigureAwait(false);
            if (args[0] == "prepare")
            {
                var runtime = await installation.PrepareRuntimeAsync(cancellation.Token).ConfigureAwait(false);
                Console.WriteLine(JsonSerializer.Serialize(runtime, ReleaseManifest.JsonOptions));
                return 0;
            }
            var state = args[0] switch
            {
                "install" or "install-local" => await installation.InstallAsync(source!, args[3], cancellation.Token).ConfigureAwait(false),
                "rollback" => await installation.RollbackAsync(cancellation.Token).ConfigureAwait(false),
                _ => installation.ReadState(),
            };
            if (args[0] == "verify")
            {
                if (state is null) throw new InvalidDataException("No installed version.");
                await installation.VerifyAsync(state.Current, cancellation.Token).ConfigureAwait(false);
            }
            Console.WriteLine(JsonSerializer.Serialize(state, ReleaseManifest.JsonOptions));
            return 0;
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or HttpRequestException or JsonException
            or ArgumentException or OperationCanceledException or UnauthorizedAccessException or Win32Exception)
        {
            Console.Error.WriteLine($"Update failed: {ex.GetType().Name}. {ex.Message}");
            return 1;
        }
    }

    private static IReleaseSource? CreateSource(string[] args)
    {
        // Reject invalid inputs before creating the installation directory.
        if (args[0] is not ("install" or "install-local")) return null;
        Hashing.Validate(args[3]);
        return args[0] == "install"
            ? new Downloader(Downloader.ValidateUri(args[2]))
            : new LocalReleaseSource(args[2], args[1]);
    }

    private static void ValidateArguments(string[] args)
    {
        if (args.Length < 2) throw new ArgumentException(Usage);
        var valid = args[0] switch
        {
            "install" or "install-local" => args.Length == 4,
            "launch" => args.Length == 2 || args.Length >= 3 && args[2] == "--",
            "verify" or "status" or "rollback" or "prepare" => args.Length == 2,
            _ => false,
        };
        if (!valid) throw new ArgumentException(Usage);
    }
}
