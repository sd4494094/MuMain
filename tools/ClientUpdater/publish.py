#!/usr/bin/env python3
"""Publish an explicitly selected runtime as a content-addressed updater feed."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def portable_path(value):
    if not value or len(value) > 240 or "\\" in value:
        raise ValueError("Invalid portable path")
    for part in value.split("/"):
        if (part in ("", ".", "..") or part.endswith((" ", "."))
                or any(ord(c) < 32 or c in '<>:"|?*' for c in part)
                or re.match(r"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)", part, re.I)):
            raise ValueError("Unsafe portable path")


def publish(source, output, version, platform, entry):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", version):
        raise ValueError("Invalid version")
    portable_path(entry)
    if source.is_symlink():
        raise ValueError("Source must not be a symbolic link")
    source = source.resolve(strict=True)
    output = output.absolute()
    if output == source or source in output.parents:
        raise ValueError("Feed must be outside its runtime input")
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    rows, names, directories = [], set(), {}
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ValueError("Runtime must not contain symbolic links")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("Runtime contains a special file")
        name = path.relative_to(source).as_posix()
        portable_path(name)
        if name.split("/")[0].lower() == ".release.json" or name.lower() in names:
            raise ValueError("Duplicate or reserved path")
        names.add(name.lower())
        parent = Path(name).parent
        while str(parent) != ".":
            key = str(parent).lower()
            if key in directories and directories[key] != str(parent):
                raise ValueError("Directories differ only by case")
            directories[key] = str(parent)
            parent = parent.parent
        digest = file_hash(path)
        rows.append({"path": name, "bytes": path.stat().st_size, "sha256": digest,
                     "executable": bool(path.stat().st_mode & stat.S_IXUSR) or name == entry})
    if entry not in {r["path"] for r in rows} or not rows or len(rows) > 100_000:
        raise ValueError("Entry point missing or file count invalid")
    if any(key in names for key in directories):
        raise ValueError("A file is also a directory")
    manifest = {"format": 1, "version": version, "platform": platform, "entryPoint": entry, "files": rows}
    raw = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    if len(raw) > 16 * 1024 * 1024 or sum(r["bytes"] for r in rows) > 1 << 40:
        raise ValueError("Release exceeds updater limits")
    # A failed publication retains its incomplete output, but never a usable manifest.
    objects = output / "objects"
    objects.mkdir(parents=True)
    for row in rows:
        target = objects / row["sha256"]
        if target.exists():
            continue
        shutil.copyfile(source / row["path"], target)
        if target.stat().st_size != row["bytes"] or file_hash(target) != row["sha256"]:
            raise ValueError("Runtime changed while publishing")
    (output / "manifest.json").write_bytes(raw)
    return {"manifest_sha256": hashlib.sha256(raw).hexdigest(), "files": len(rows),
            "bytes": sum(row["bytes"] for row in rows), "objects": len(list(objects.iterdir()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--platform", required=True, choices=("linux-x64", "win-x64", "osx-arm64", "osx-x64", "linux-arm64"))
    parser.add_argument("--entry", required=True)
    args = parser.parse_args()
    print(json.dumps(publish(args.source, args.output, args.version, args.platform, args.entry), indent=2))


if __name__ == "__main__":
    main()
