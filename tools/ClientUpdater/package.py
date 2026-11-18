#!/usr/bin/env python3
"""Bundle a published Linux x64 updater and an explicit feed for offline installation."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import stat

from publish import file_hash, portable_path

PLATFORM = "linux-x64"
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
UPDATER_FILES = ("ClientUpdater", "ClientUpdater.dll", "ClientUpdater.deps.json",
                 "ClientUpdater.runtimeconfig.json", "System.Private.CoreLib.dll",
                 "libcoreclr.so", "libhostfxr.so", "libhostpolicy.so")
RUNTIME_NOTICES = ("LICENSE.TXT", "THIRD-PARTY-NOTICES.TXT")


def reject_links(path):
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("Package paths must not contain symbolic links")


def separate(first, second):
    if first == second or first in second.parents or second in first.parents:
        raise ValueError("Package inputs and output must be separate directories")


def input_files(directory):
    reject_links(directory)
    if not directory.is_dir():
        raise ValueError("Input directory is missing")
    rows = []
    for path in sorted(directory.rglob("*")):
        reject_links(path)
        if path.is_dir():
            continue
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("Package input contains a special file")
        name = path.relative_to(directory).as_posix()
        portable_path(name)
        rows.append((name, path.stat().st_size, file_hash(path)))
    return rows


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result


def read_manifest(feed, digest):
    path = feed / "manifest.json"
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError("Manifest is too large")
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Manifest checksum mismatch")
    manifest = json.loads(raw, object_pairs_hook=unique_object)
    if (set(manifest) != {"format", "version", "platform", "entryPoint", "files"}
            or manifest["format"] != 1 or manifest["platform"] != PLATFORM):
        raise ValueError("Only format 1 Linux x64 feeds can be packaged")
    if not isinstance(manifest["files"], list) or not 0 < len(manifest["files"]) <= 100_000:
        raise ValueError("Invalid file list")
    return manifest


def validate_feed(feed, rows, digest):
    manifest = read_manifest(feed, digest)
    actual = {name: (size, checksum) for name, size, checksum in rows}
    expected = {"manifest.json"}
    names = set()
    entry_found = False
    for row in manifest["files"]:
        if set(row) != {"path", "bytes", "sha256", "executable"}:
            raise ValueError("Invalid file entry")
        name = row["path"]
        portable_path(name)
        if name.casefold() in names:
            raise ValueError("Duplicate release path")
        names.add(name.casefold())
        checksum = row["sha256"]
        if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
            raise ValueError("Invalid object checksum")
        key = "objects/" + checksum
        if actual.get(key) != (row["bytes"], checksum):
            raise ValueError("Missing or corrupt feed object")
        expected.add(key)
        entry_found |= name == manifest["entryPoint"] and row["executable"] is True
    if not entry_found or set(actual) != expected:
        raise ValueError("Feed has no executable entry or contains unexpected files")
    return manifest


def validate_updater(updater, rows):
    actual = {name for name, _, _ in rows}
    if not set(UPDATER_FILES).issubset(actual):
        raise ValueError("Use a full self-contained Linux x64 publish directory")
    options = json.loads((updater / "ClientUpdater.runtimeconfig.json").read_text())["runtimeOptions"]
    frameworks = options.get("includedFrameworks", [])
    if options.get("framework") or options.get("frameworks") or not any(
            item.get("name") == "Microsoft.NETCore.App" for item in frameworks):
        raise ValueError("Updater is framework dependent")
    if not updater.joinpath("ClientUpdater").stat().st_mode & stat.S_IXUSR:
        raise ValueError("Updater apphost is not executable")


def copy_verified(source, destination, rows):
    for name, size, checksum in rows:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, target)
        if target.stat().st_size != size or file_hash(target) != checksum:
            raise ValueError("Package input changed while copying")


def write_script(path, body):
    path.write_text("#!/bin/sh\nset -eu\n" + body, encoding="utf-8")
    path.chmod(0o755)


def package(updater, feed, output, digest, runtime_notices):
    updater, feed, output = (p.absolute() for p in (updater, feed, output))
    for path in (updater, feed, output):
        reject_links(path)
    updater, feed, output = (p.resolve() for p in (updater, feed, output))
    separate(updater, feed)
    separate(updater, output)
    separate(feed, output)
    if output.exists():
        raise FileExistsError(output)
    updater_rows, feed_rows = input_files(updater), input_files(feed)
    validate_updater(updater, updater_rows)
    manifest = validate_feed(feed, feed_rows, digest)
    runtime_notices = runtime_notices.absolute()
    notice_rows = []
    for name in RUNTIME_NOTICES:
        path = runtime_notices / name
        reject_links(path)
        if not path.is_file() or not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("Runtime license and third party notices are required")
        notice_rows.append((name, path.stat().st_size, file_hash(path)))
    separate(runtime_notices.resolve(), output)
    output.mkdir(parents=True)
    copy_verified(updater, output / "updater", updater_rows)
    copy_verified(feed, output / "feed", feed_rows)
    copy_verified(runtime_notices, output / "licenses/dotnet", notice_rows)
    metadata = {"format": 1, "platform": PLATFORM, "version": manifest["version"],
                "manifestSha256": digest, "updaterSha256": file_hash(output / "updater/ClientUpdater.dll")}
    (output / "package.json").write_text(json.dumps(metadata, indent=2) + "\n")
    location = 'bundle=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)\n'
    write_script(output / "install.sh", '''if [ "$#" -ne 1 ]; then
    printf '%s\\n' 'Usage: install.sh INSTALL_DIRECTORY' >&2
    exit 2
fi
''' + location + '"$bundle/updater/ClientUpdater" install-local "$1" "$bundle/feed" "' + digest + '"\n'
                 + 'exec "$bundle/updater/ClientUpdater" prepare "$1"\n')
    write_script(output / "launch.sh", '''if [ "$#" -lt 1 ]; then
    printf '%s\\n' 'Usage: launch.sh INSTALL_DIRECTORY [CLIENT_ARGUMENTS...]' >&2
    exit 2
fi
''' + location + 'installation=$1\nshift\nexec "$bundle/updater/ClientUpdater" launch "$installation" -- "$@"\n')
    (output / "README.txt").write_text(
        'Linux x64 offline client bundle\n\n'
        'Install: ./install.sh "/path/to/player install"\n'
        'Launch: ./launch.sh "/path/to/player install" [client arguments...]\n'
        'Verify: ./updater/ClientUpdater verify "/path/to/player install"\n'
        'Rollback: ./updater/ClientUpdater rollback "/path/to/player install"\n'
        'Use another trusted bundle install.sh to update; close the game first.\n'
        'No installed .NET, Python or network is needed for installation.\n'
        'Linux native runtime/game libraries are still required.\n'
        'Keep this bundle, old releases and runs for rollback and settings recovery.\n'
        'Use a separate player directory outside this bundle.\n'
        'config.ini and Data/Macro.txt migrate from the latest run on version changes.\n'
        'Other player files remain in their old runs.\n'
        'Obtain the package digest through a trusted distribution channel;\n'
        'the bundled checksums alone do not authenticate this bundle.\n', encoding="utf-8")
    checksums = [{"path": p.relative_to(output).as_posix(), "bytes": p.stat().st_size,
                  "sha256": file_hash(p)} for p in sorted(output.rglob("*")) if p.is_file()]
    (output / "SHA256SUMS.json").write_text(json.dumps(checksums, indent=2) + "\n")
    return {**metadata, "files": len(checksums) + 1, "output": str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("updater", type=Path)
    parser.add_argument("feed", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--runtime-notices", type=Path, required=True,
                        help="Matching Microsoft.NETCore.App.Runtime NuGet package directory")
    args = parser.parse_args()
    print(json.dumps(package(args.updater, args.feed, args.output, args.manifest_sha256, args.runtime_notices), indent=2))


if __name__ == "__main__":
    main()
