#!/usr/bin/env python3
"""Assemble a fresh, offline MuMain asset candidate with auditable provenance."""

import argparse
import collections
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path


ASSET_ROOTS = ("Data", "fonts")
CHUNK_BYTES = 1024 * 1024
BLOCKED_SUFFIXES = {
    ".exe", ".dll", ".com", ".scr", ".msi", ".bat", ".cmd", ".ps1",
    ".sh", ".so", ".dylib", ".py", ".pyo", ".pyc", ".lnk", ".url",
}
BLOCKED_HEADERS = (b"MZ", b"\x7fELF", b"#!")
MUEX_JEWEL_HEADER = b"BM\xc2\x09"
PLAIN_BMD_HEADER = b"BMD\x0a"
# The original models were checked byte for byte and load with the plain BMD header.
REVIEWED_JEWEL_MODELS = {
    "data/item/customjewel01.bmd": "bdff13f3724f596381ccc69e422f2ae42364aae99519c5d5ae710b0ef790dae5",
    "data/item/customjewel02.bmd": "932d47565e0d6e6cd1c19e9b60d6de637caeccc8c448fd494dc05e87de3d3047",
    "data/item/customjewel03.bmd": "5dca648d6d5f5f9dacaf9872497dd66e8b49b6929fe0c7590687940f540d84d1",
    "data/item/customjewel04.bmd": "23df3c3dc75bb2b8658a6043bffb57311813d47a44b79baacb41b3eaa74ebdab",
    "data/item/customjewel05.bmd": "2cc6cb554e10ba92f008db5933b1a63211fd320f716f926cdc8259dc75906e26",
    "data/item/customjewel06.bmd": "267f5f0cd3935d2c73de5b0f348701c685496a0aec01583ba3bd82bd06e60a3e",
    "data/item/customjewel07.bmd": "6aad92bda3b3e43379ec5055c9ff657eed44be6d20ca7086145a5ce86e50b86b",
}
REQUIRED_ASSETS = (
    "Data/Local/ServerList.json", "Data/Monsters/Monsters.json",
    "Data/Monsters/Models.json", "Data/Monsters/Sounds.json",
    "Data/Audio/SoundFiles.json", "Data/Audio/SoundEvents.json",
    "Data/Maps/ObjectSounds.json", "Data/Models/ModelFiles.json",
    "Data/Effects/EffectTypes.json", "Data/Items/Group00_Sword.json",
    "Data/Items/Models/SharedModels.json",
    "Data/Interface/RmlUi/themes/legacy/base.rcss",
    "Data/Interface/RmlUi/themes/modern/base.rcss", "Data/Interface/RmlUi/login_scene.rml",
    "fonts/LiberationSans-Regular.ttf", "fonts/NotoSansSC-Regular.otf",
)


def digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(CHUNK_BYTES), b""):
            hasher.update(block)
    return hasher.hexdigest()


def validate_paths(muex, mumain, output, supplements=()):
    for root in (muex, mumain, *supplements):
        if not root.is_dir():
            raise ValueError(f"Input directory is missing: {root}")
        if root == output or root in output.parents or output in root.parents:
            raise ValueError("Output and inputs must be disjoint directories")
    if output.exists() or output.is_symlink():
        raise ValueError(f"Output must not exist: {output}")


def blocked_reason(path):
    if path.suffix.lower() in BLOCKED_SUFFIXES:
        return "executable-or-script-extension"
    with path.open("rb") as source:
        if source.read(4).startswith(BLOCKED_HEADERS):
            return "executable-or-script-header"
    return None


def asset_root(root, name):
    matches = [p for p in root.iterdir() if p.name.casefold() == name.casefold()]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous asset root in {root}: {name}")
    return matches[0] if matches else None


def collect_tree(root, label, skip_symlinks):
    files, excluded = {}, []
    for name in ASSET_ROOTS:
        directory = asset_root(root, name)
        if directory is None:
            continue
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(f"Asset root must be a real directory: {directory}")
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                if skip_symlinks:
                    excluded.append({"source": label, "path": path.relative_to(root).as_posix(),
                                     "reason": "symlink-not-followed"})
                    continue
                raise ValueError(f"Input symlinks are not supported: {path}")
            if not path.is_file():
                continue
            relative = str(Path(name) / path.relative_to(directory)).replace("\\", "/")
            key = relative.casefold()
            reason = blocked_reason(path)
            if reason:
                excluded.append({"source": label, "path": relative, "reason": reason})
                continue
            if key in files:
                raise ValueError(f"Case-insensitive file collision: {relative}")
            files[key] = {"source": label, "source_path": str(path), "path": relative,
                          "bytes": path.stat().st_size, "sha256": digest(path)}
    return files, excluded


def merge_assets(muex, mumain, prefer_mumain):
    merged, overlaps = dict(muex), []
    for key, incoming in mumain.items():
        previous = merged.get(key)
        if previous is None:
            merged[key] = incoming
            continue
        identical = previous["sha256"] == incoming["sha256"]
        overlap = {"path": incoming["path"], "identical": identical,
                   "muex": previous, "mumain": incoming,
                   "selected_source": "mumain" if prefer_mumain else "muex"}
        overlaps.append(overlap)
        if not identical and not prefer_mumain:
            raise ValueError(f"Different content at {incoming['path']}; use --prefer-mumain explicitly")
        if prefer_mumain:
            merged[key] = incoming
    validate_destination_names(merged.values())
    return merged, overlaps


def validate_destination_names(rows):
    files = {row["path"].casefold() for row in rows}
    directory_spellings = {}
    for row in rows:
        for directory in Path(row["path"]).parents:
            name = directory.as_posix()
            if name == ".":
                continue
            key = name.casefold()
            if key in files:
                raise ValueError(f"File/directory collision: {name}")
            previous = directory_spellings.setdefault(key, name)
            if previous != name:
                raise ValueError(f"Directory case mismatch: {previous} / {name}")


def copy_verified(row, output):
    source, destination = Path(row["source_path"]), output / row["path"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, destination.open("xb") as writer:
        shutil.copyfileobj(reader, writer, CHUNK_BYTES)
    if destination.stat().st_size != row["bytes"] or digest(destination) != row["sha256"]:
        raise ValueError(f"Source changed during assembly: {source}")
    if source.stat().st_ino == destination.stat().st_ino and source.stat().st_dev == destination.stat().st_dev:
        raise ValueError(f"Output unexpectedly shares source inode: {source}")


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def make_report(muex, mumain, output, rows, overlaps, excluded):
    selected = {row["path"].casefold() for row in rows}
    missing = [p for p in REQUIRED_ASSETS if p.casefold() not in selected]
    return {
        "schema_version": 1, "status": "assembled-unverified-candidate",
        "inputs": {"muex": str(muex), "mumain_assets": str(mumain)},
        "output": str(output), "files": len(rows), "bytes": sum(r["bytes"] for r in rows),
        "source_counts": dict(collections.Counter(r["source"] for r in rows)),
        "missing_required_assets": missing, "overlaps": overlaps, "excluded": excluded,
        "source_root_entries_not_imported": {
            "muex": sorted(p.name for p in muex.iterdir() if p.name.casefold() not in {n.casefold() for n in ASSET_ROOTS}),
            "mumain": sorted(p.name for p in mumain.iterdir() if p.name.casefold() not in {n.casefold() for n in ASSET_ROOTS}),
        },
        "unresolved": [
            "GameData.rpk and OZS content not decoded",
            "Item, monster, map, shop and protocol identifiers not converted or verified",
            "MuMain JSON definitions do not prove MuEx gameplay equivalence",
            "Input may include local assets outside Git; source hashes identify the actual copied data",
            "Model, texture, animation and UI runtime compatibility not verified",
            "NativeAOT network library and client executable must come from a matching build",
            "No game launch, network access, server integration or deployment performed",
        ],
    }


def baseline_git_identity(root, rows):
    try:
        repository = Path(subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"], text=True,
            stderr=subprocess.DEVNULL).strip())
        commit = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        tracked = set(subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--full-name", "-z", "--", str(root)], text=True).split("\0"))
    except (OSError, subprocess.CalledProcessError):
        return {"status": "not-a-git-checkout"}
    for row in rows:
        if row["source"] == "mumain":
            relative = Path(row["source_path"]).relative_to(repository).as_posix()
            row["git_tracked"] = relative in tracked
    return {"repository": str(repository), "commit": commit,
            "note": "Commit identifies code only; local/uncommitted asset bytes are identified by file hashes."}


def add_supplements(merged, supplements, skip_symlinks):
    excluded = []
    for index, root in enumerate(supplements, start=1):
        incoming, omitted = collect_tree(root, f"supplement:{index}", skip_symlinks)
        if not incoming:
            raise ValueError(f"Supplement contains no importable assets: {root}")
        for key, row in incoming.items():
            if key in merged:
                raise ValueError(f"Supplement must not replace an existing asset: {row['path']}")
            merged[key] = row
        excluded.extend(omitted)
    validate_destination_names(merged.values())
    return excluded


def quest_overrides(muex, merged, encoding, language):
    # Import lazily: the standalone converter reuses this module's path/hash helpers.
    from import_quest_tables import prepare_resources
    resources, report = prepare_resources(muex, encoding, language)
    report["replaced_assets"] = []
    for relative, data in resources.items():
        previous = merged.get(relative.casefold())
        if previous:
            report["replaced_assets"].append(previous.copy())
        original_name = Path(relative).name
        if original_name.casefold().startswith("questwords"):
            original_name = "QuestWords.bmd"
        source = report["inputs"][original_name]
        merged[relative.casefold()] = dict(
            source="muex-quest-import", source_path=source["path"], path=relative,
            bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
            source_sha256=source["sha256"], transformation=(
                "strict-text-to-utf8" if "QuestWords" in relative else "unchanged-table-bytes"))
    validate_destination_names(merged.values())
    return resources, report


def write_generated_resource(relative, data, output):
    destination = output / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as target:
        target.write(data)
    if digest(destination) != hashlib.sha256(data).hexdigest():
        raise ValueError(f"Generated asset verification failed: {relative}")


def normalize_reviewed_jewel_models(merged):
    resources = {}
    for key, reviewed_hash in REVIEWED_JEWEL_MODELS.items():
        row = merged.get(key)
        if row is None or row["source"] != "muex" or row["sha256"] != reviewed_hash:
            continue
        source = Path(row["source_path"])
        original = source.read_bytes()
        if hashlib.sha256(original).hexdigest() != reviewed_hash or not original.startswith(MUEX_JEWEL_HEADER):
            raise ValueError(f"Jewel model changed during assembly: {source}")
        converted = PLAIN_BMD_HEADER + original[len(MUEX_JEWEL_HEADER):]
        resources[row["path"]] = converted
        # Replace the row so that overlap evidence can still refer to the original input.
        merged[key] = dict(
            row, source="muex-jewel-model-import", source_sha256=reviewed_hash,
            sha256=hashlib.sha256(converted).hexdigest(), transformation="plain-bmd-header",
        )
    return resources


def assemble(muex, mumain, output, prefer_mumain=False, skip_symlinks=False, supplements=(),
             quest_encoding=None, quest_language="Eng", *, item_presentation=None):

    muex, mumain, output = muex.resolve(), mumain.resolve(), output.absolute()
    supplements = tuple(path.resolve() for path in supplements)
    if output.is_symlink():
        raise ValueError("Output must not be a symlink")
    output = output.resolve()
    validate_paths(muex, mumain, output, supplements)
    original, excluded_original = collect_tree(muex, "muex", skip_symlinks)
    baseline, excluded_baseline = collect_tree(mumain, "mumain", skip_symlinks)
    if not original or not baseline:
        raise ValueError("Both inputs must contain importable assets")
    merged, overlaps = merge_assets(original, baseline, prefer_mumain)
    excluded_supplements = add_supplements(merged, supplements, skip_symlinks)
    generated_resources, quest_report, item_report = {}, None, None
    if quest_encoding is not None:
        generated_resources, quest_report = quest_overrides(muex, merged, quest_encoding, quest_language)
    if item_presentation is not None:
        from import_item_presentation import prepare_item_presentation
        resources, item_report = prepare_item_presentation(item_presentation.resolve(), merged)
        generated_resources.update(resources)
        validate_destination_names(merged.values())
    generated_resources.update(normalize_reviewed_jewel_models(merged))
    rows = sorted(merged.values(), key=lambda row: row["path"])
    output.mkdir(parents=True, exist_ok=False)
    marker = output / ".assembly-incomplete"
    marker.write_text("Assembly in progress; do not use this directory.\n", encoding="utf-8")
    for row in rows:
        if row["path"] in generated_resources:
            write_generated_resource(row["path"], generated_resources[row["path"]], output)
        else:
            copy_verified(row, output)
    if quest_report:
        for item in quest_report["inputs"].values():
            if digest(Path(item["path"])) != item["sha256"]:
                raise ValueError(f"Quest source changed during assembly: {item['path']}")
        write_json(output / "quest-import-report.json", quest_report)
    report = make_report(muex, mumain, output, rows, overlaps,
                         excluded_original + excluded_baseline + excluded_supplements)
    if quest_report:
        report["quest_import"] = {key: quest_report[key] for key in ("status", "source_encoding", "language", "records")}
    if item_report:
        report["item_presentation"] = item_report
    report["inputs"]["supplements"] = [str(path) for path in supplements]
    report["mumain_git"] = baseline_git_identity(mumain, rows)
    write_json(output / "asset-manifest.json", {"schema_version": 1, "files": rows})
    write_json(output / "assembly-report.json", report)
    marker.unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--muex", type=Path, required=True)
    parser.add_argument("--mumain-assets", type=Path, default=Path(__file__).resolve().parents[2] / "src/bin")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prefer-mumain", action="store_true",
                        help="Explicitly select MuMain content for overlaps; retain both source hashes in the report")
    parser.add_argument("--skip-symlinks", action="store_true",
                        help="Explicitly omit and report input symlinks instead of failing; never follow them")
    parser.add_argument("--supplement-assets", type=Path, action="append", default=[],
                        help="Add an explicitly chosen Data/fonts tree; cannot replace any existing asset; repeatable")
    parser.add_argument("--muex-quest-encoding", choices=("gb18030", "cp936", "utf-8"),
                        help="Explicitly preserve original quest definitions and transcode original quest words")
    parser.add_argument("--quest-language", default="Eng",
                        help="Legacy table language directory for converted quest words")
    parser.add_argument("--item-presentation", type=Path,
                        help="Merge a reviewed presentation manifest into the output item and model catalogs")
    args = parser.parse_args()
    try:
        report = assemble(args.muex, args.mumain_assets, args.output, args.prefer_mumain,
                          args.skip_symlinks, args.supplement_assets, args.muex_quest_encoding, args.quest_language,
                          item_presentation=args.item_presentation)
    except (OSError, ValueError) as error:
        print(f"Assembly failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps({key: report[key] for key in ("status", "output", "files", "bytes", "source_counts", "missing_required_assets")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
