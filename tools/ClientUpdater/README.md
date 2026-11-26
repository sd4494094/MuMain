# Client updater

This command-line tool installs versioned client runtimes from an HTTP feed,
verifies every file, resumes incomplete downloads, and switches or rolls back the
selected release, then launches a separate writable player copy. Development uses
.NET 10; a self-contained Linux bundle includes its own runtime.
It is separate from the OpenMU Windows Forms launcher and does not automatically
check for updates.

Build once, then run the resulting DLL:

```bash
dotnet build tools/ClientUpdater/ClientUpdater.csproj -c Release
dotnet tools/ClientUpdater/bin/Release/net10.0/ClientUpdater.dll status /path/to/install
```

## Publish a runtime

Select an assembled player runtime containing the executable, native network
library, UI, data, fonts and shaders. Use a clean runtime without credentials,
player configuration or logs. The publisher includes **all** files under the
input directory; it never infers which files are safe to distribute. On macOS,
select the directory inside the application bundle with the executable and data.

```bash
python3 tools/ClientUpdater/publish.py /path/to/runtime /path/to/new-feed \
  --version client-v1 --platform linux-x64 --entry Main
```

The output directory must not exist. The input is read only. Serve the generated
`manifest.json` and `objects/` directory together over HTTPS. Windows feeds use
`--platform win-x64 --entry Main.exe`; publish the Windows runtime separately.
The JSON result prints the manifest SHA256. Distribute that digest through a
trusted channel along with the URL. Fetching a checksum from the same untrusted
feed would not authenticate it. There is no automatic unsigned "latest" channel.

## Install, update and roll back

```bash
dotnet ClientUpdater.dll install /path/to/install https://host/client/manifest.json TRUSTED_SHA256
dotnet ClientUpdater.dll install-local /path/to/install /path/to/feed TRUSTED_SHA256
dotnet ClientUpdater.dll verify /path/to/install
dotnet ClientUpdater.dll status /path/to/install
dotnet ClientUpdater.dll rollback /path/to/install
dotnet ClientUpdater.dll prepare /path/to/install
dotnet ClientUpdater.dll launch /path/to/install -- /u127.0.0.1 /p44406
```

Use `install` again with a new URL/digest to update, or with the same inputs to
resume a failed attempt. Each object is verified by exact byte count and SHA256.
An incomplete object remains in `downloads/` and is requested using HTTP Range;
servers ignoring Range restart that object from zero. Network errors retry up to
three times; invalid hashes, lengths or range metadata reject the attempt.
HTTP is allowed only for loopback testing, and redirects are rejected. Query
strings and embedded URL credentials are not supported.

`install-local` reads the same manifest and content-addressed objects directly
from a local feed without HTTP. It uses the same validation, staging, selector
and rollback rules. Keep the feed outside the installation directory; equal or
nested directories and symbolic links are rejected. Source objects are never
modified. A failed copy leaves the selected release unchanged.

## Offline Linux bundle

Publish a self-contained Linux x64 updater, then bundle it with a clean feed:

```bash
dotnet publish tools/ClientUpdater/ClientUpdater.csproj -c Release -r linux-x64 \
  --self-contained true -p:PublishSingleFile=false -p:PublishTrimmed=false \
  -o out/client-updater-linux
python3 tools/ClientUpdater/package.py out/client-updater-linux /path/to/feed \
  /path/to/new-bundle --manifest-sha256 TRUSTED_SHA256 \
  --runtime-notices /path/to/microsoft.netcore.app.runtime.linux-x64/RUNTIME_VERSION
```

Use the runtime NuGet package matching `includedFrameworks` in the published
`ClientUpdater.runtimeconfig.json` for the license and third party notices.
The bundle retains these notices and all existing payload files, including font
licenses. Inputs are read only, paths must not overlap, and the output must be
new. The packager verifies all objects and every copied file, then writes
`SHA256SUMS.json`. Distribute the bundle's archive digest through a trusted
channel; its own checksums detect corruption but do not authenticate its source.

On the player's Linux x64 machine:

```bash
./install.sh "/path/to/player install"
./launch.sh "/path/to/player install" /u127.0.0.1 /p44406
./updater/ClientUpdater verify "/path/to/player install"
./updater/ClientUpdater rollback "/path/to/player install"
```

The player needs no installed .NET, Python or network for offline installation.
The shell scripts use normal POSIX shell utilities; the OS native dependencies
of .NET and the game must still be present. Keep the bundle and installation in
separate directories. Close the game before running a newer trusted bundle's
`install.sh` against the same installation to update. Launching after rollback
prepares the previous version with the latest supported player preferences.
Installer scripts pass directory names and client arguments literally, including
spaces and non-ASCII text. Failed installation does not launch the game.

Completed payloads live in `releases/<version>-<manifest-sha256>/`. The
`current.json` selector contains `current` and `previous` release identities.
The updater builds and verifies the whole release before replacing this single
selector on the same filesystem. Failed downloads or selector replacement leave
the previously selected release intact. Retrying can activate an already prepared
release without downloading it again. `rollback` verifies the previous release
before swapping the identities. All commands hold an exclusive installation lock.

Treat installed releases as immutable package storage. `prepare` verifies the
selected package and creates a private writable directory under `runs/`, recorded
by `runtime.json`. `launch` prepares it when needed and starts that copy's actual
executable, passing client arguments after `--` literally. The game changes its
working directory to the executable's directory, so this copy keeps its writes
out of the installed release. The launcher waits and returns the game's exit code.

On first preparation, `config.ini.template` seeds `config.ini`. On an upgrade or
rollback, the latest run's `config.ini` and `Data/Macro.txt` migrate to a fresh run;
rollback keeps the player's latest preferences rather than older defaults. These
are the supported player settings files; custom edited data, mods, downloaded shop
scripts, logs and caches are retained in their old runs but do not migrate. Runs
for the same selected release are reused after verifying their immutable files.
Missing previous runs and linked user files reject migration instead of silently
discarding preferences. Old packages and runs are kept for recovery.

The exclusive installation lock stays held while the game runs. A session record
also prevents an update or second launch after the launcher dies while its game
still runs. A confirmed exited child permits reclaiming the record. If launch was
interrupted between recording intent and identifying the child, `session.json`
remains and commands refuse to proceed: inspect the owned processes and retain a
copy of the record before removing it after confirming the game is closed. There
is no automatic guess or forced game termination. On Linux, session identity uses
the kernel process start counter and boot identity, avoiding reconstructed wall
clock differences across .NET processes. Other platforms use OS process start time.

This version does not update itself, remove old releases, or supply a Windows
installer. Do not point it at an existing live game folder. Keep the cache and
previous release until they are no longer needed for recovery. A damaged completed
release or run fails verification and is retained for inspection; it is not
silently repaired or deleted. On Unix, run directories are created private to the
owner and migrated settings are owner readable/writable. On Windows, use an
installation root under your own user profile and its normal user ACLs.

The selector replacement is atomic for normal filesystem operations. Sudden power
loss, disk/controller failures and Windows file-lock/antivirus behavior require
target-platform acceptance; Linux tests do not establish those guarantees.

## Test

Run the registered CTest module without the native game build:

```bash
cmake -S tests/updater -B out/updater-tests
ctest --test-dir out/updater-tests --output-on-failure
```

CTest builds the updater once, then uses the same binaries for the loopback HTTP
and local-feed/process tests, using a small executable fixture for launch checks.
Tests cover clean installation, upgrade, rollback,
interrupted download resumed by a new process, ignored/invalid ranges, bad hashes,
missing payload, redirects, unsafe and conflicting paths, symbolic links,
concurrent updaters, tampered installations, and selector publication failure.
Launch tests exercise literal arguments and cwd, mutable preferences across both
upgrade and rollback, child exit codes, missing or linked user files, modified
runtime code, runtime selector failure, an active game's exclusive lock, and a
killed launcher with its owned fixture still alive. Fixture failure tests do not
establish crash recovery or clean Windows acceptance for the actual game.

To test the published apphost with the same HTTP, launch and local-feed cases:

```bash
DOTNET=/path/to/dotnet CLIENT_UPDATER_EXECUTABLE=/path/to/publish/ClientUpdater \
  CLIENT_UPDATER_FIXTURE=/path/to/built/fixture \
  python3 -m unittest discover -s tests -p 'test_client_updater*.py' -v
CLIENT_UPDATER_PUBLISH=/path/to/publish \
  CLIENT_UPDATER_RUNTIME_NOTICES=/path/to/runtime-nuget-package \
  python3 tests/test_client_distribution.py
```

The distribution cases exercise actual bundle scripts with only `dirname` on
PATH and a nonexistent DOTNET_ROOT, using a shell launch fixture. They cover
installation, literal arguments/exit codes, upgrade/rollback with current player
settings, damaged sources, rejected packaging inputs and bundle file checksums.
On Linux they can also run in a private network namespace with no interfaces
enabled. These are installer tests, not gameplay acceptance.
