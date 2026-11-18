#!/usr/bin/env python3
"""Audit explicit MuMain JSON resource references without loading game code."""

import argparse
import collections
import hashlib
import json
import os
import re
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parents[2]
GAME_DATA = "src/source/Data/GameData/"
CONTRACT_FILES = (
    GAME_DATA + "Common/DataPaths.cpp",
    GAME_DATA + "ItemData/ItemModelJsonFormat.cpp",
    GAME_DATA + "ItemData/ItemDataValidation.cpp",
    GAME_DATA + "ItemData/ItemTextureFiles.cpp",
    GAME_DATA + "ItemData/ItemJsonCommon.cpp",
    GAME_DATA + "ItemData/ItemJsonCommon.h",
    GAME_DATA + "MonsterData/MonsterModelsJson.cpp",
    GAME_DATA + "MonsterData/MonsterModelSlots.cpp",
    GAME_DATA + "MonsterData/MonsterSoundsJson.cpp",
    GAME_DATA + "MonsterData/MonsterSoundValidation.cpp",
    GAME_DATA + "MonsterData/MonsterSoundIds.cpp",
    GAME_DATA + "ModelData/ModelFiles.cpp",
    GAME_DATA + "ModelData/ModelFileSymbols.cpp",
    GAME_DATA + "SoundData/SoundFilesJson.cpp",
    GAME_DATA + "MapData/MapObjectSoundsJson.cpp",
    GAME_DATA + "MapData/MapObjectSound.h",
    GAME_DATA + "MapData/MapRef.cpp",
    GAME_DATA + "MapData/MapRef.h",
    "src/source/Data/DataHandler/ItemData/ItemJsonStorage.cpp",
    "src/source/Data/DataHandler/ItemData/ItemModelLoader.cpp",
    "src/source/Data/DataHandler/MonsterData/MonsterModelLoader.cpp",
    "src/source/Audio/SoundIds.cpp",
    "src/source/Core/Globals/_define.h",
    "src/source/Core/Platform/PathResolve.cpp",
    "src/source/Core/Platform/WinApiShims.h",
    "src/source/Core/Platform/Audio/MiniAudioBackend.cpp",
    "src/source/Render/Models/ZzzBMD.cpp",
    "src/source/Render/Textures/ZzzTexture.cpp",
    "src/source/Render/Sprites/GlobalBitmapLoad.cpp",
)
LIMITATIONS = [
    "Checks explicit resource references and identities only, not the complete C++ JSON schema.",
    "Does not decode BMD meshes, animation bodies, RPK/OZS or texture/audio payloads.",
    "Texture folder existence does not establish complete model texture coverage.",
    "Missing loose files can require separate pack/overlay review; no environment overlay is read.",
    "Map references are server map/stage identifiers, not inferred WorldN resource directories.",
    "No executable, client, server, network connection or renderer is started.",
    "MuMain identities are checked, not MuEx gameplay IDs or OpenMU server compatibility.",
    "SoundEvents/SoundFolders editor/rule references and map lighting are outside this file-reference audit.",
]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def valid_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        return False
    if value.startswith("/") or "\\" in value or ":" in value:
        return False
    return all(part and part != ".." for part in value.split("/"))


def whole(value, low, high):
    return type(value) is int and low <= value <= high


def source_contract(root):
    """Read literal lookup tables and constants; never infer identities from filenames."""
    texts = {name: (root / name).read_text() for name in CONTRACT_FILES}

    def table(name, table_names):
        rows = []
        for table_name in table_names:
            match = re.search(r"\b" + table_name + r"\[\]\s*=\s*\{(.*?)\n\};", texts[name], re.S)
            if not match:
                raise ValueError(f"source contract table not found: {table_name}")
            rows.extend(re.findall(r'\{\s*"([^"]+)"\s*,', match[1]))
        if len(rows) != len(set(rows)):
            raise ValueError(f"ambiguous source contract names: {name}")
        return set(rows)

    def constant(name, file):
        match = re.search(r"\b" + name + r"\s*=\s*(\d+)\s*;", texts[file])
        if not match:
            raise ValueError(f"source contract constant not found: {name}")
        return int(match[1])

    symbols = {
        "monster": table(GAME_DATA + "MonsterData/MonsterModelSlots.cpp", ["MonsterModelTypes", "NpcSlots"]),
        "sound": table("src/source/Audio/SoundIds.cpp", ["Names"]),
        "replacement": table(GAME_DATA + "ModelData/ModelFileSymbols.cpp", ["MonsterModelSymbols"]),
    }
    monster_sounds = re.search(r"SoundIdsOfMonsters\[\]\s*=\s*\{(.*?)\n\};",
                              texts[GAME_DATA + "MonsterData/MonsterSoundIds.cpp"], re.S)
    if not monster_sounds:
        raise ValueError("source contract table not found: SoundIdsOfMonsters")
    symbols["monster_sound"] = set(re.findall(r"\bSOUND_\w+\b", monster_sounds[1]))
    limits = {
        "groups": constant("MAX_ITEM_TYPE", "src/source/Core/Globals/_define.h"),
        "numbers": constant("MAX_ITEM_INDEX", "src/source/Core/Globals/_define.h"),
        "map": constant("MaxServerMap", GAME_DATA + "MapData/MapRef.h"),
        "stage": constant("MaxStage", GAME_DATA + "MapData/MapRef.h"),
        "object": constant("MaxMapObjectType", GAME_DATA + "MapData/MapObjectSound.h"),
    }
    evidence = [{"path": name, "sha256": sha256(root / name)} for name in CONTRACT_FILES]
    return symbols, limits, evidence


class CandidateAudit:
    def __init__(self, root, symbols, limits):
        self.root = root.resolve()
        self.symbols = symbols
        self.limits = limits
        self.references, self.issues, self.documents, self.map_refs = [], [], [], []
        self.identities = collections.defaultdict(dict)
        self.index = collections.defaultdict(list)
        self.kinds = {}
        self._index_tree()

    def issue(self, code, source, pointer, detail, severity="error"):
        self.issues.append(dict(code=code, source=source, pointer=pointer, detail=detail, severity=severity))

    def _index_tree(self):
        for directory, folders, files in os.walk(self.root, followlinks=False):
            for name in sorted(folders + files):
                path = Path(directory) / name
                relative = path.relative_to(self.root).as_posix()
                kind = "symlink" if path.is_symlink() else "directory" if path.is_dir() else "file"
                self.index[relative.lower()].append(relative)
                self.kinds[relative] = kind
                if kind == "symlink":
                    self.issue("symlink_not_followed", relative, "", "candidate contains a symbolic link")
        for paths in self.index.values():
            if len(paths) > 1:
                self.issue("case_collision", "", "", paths)

    def resolve(self, path, kind):
        options = self.index.get(path.lower(), [])
        # Refuse ambiguous candidates even if one exact spelling exists.
        if len(options) > 1:
            return "ambiguous_case", options
        if not options:
            return "missing_loose", []
        actual = options[0]
        if self.kinds[actual] != kind:
            return "wrong_kind", options
        if kind == "file" and not (self.root / actual).stat().st_size:
            return "empty_file", options
        return ("exact" if actual == path else "case_difference"), options

    def reference(self, source, pointer, value, *, base="", kind="file", suffix=None):
        row = dict(source=source, pointer=pointer, requested=value, base=base, kind=kind)
        if not valid_path(value):
            row.update(status="invalid_path", matches=[])
        elif suffix and not value.lower().endswith(suffix):
            row.update(status="invalid_extension", matches=[])
        else:
            path = "/".join(part for part in (base, value) if part)
            row["candidate_path"] = path
            row["status"], row["matches"] = self.resolve(str(Path(path)), kind)
        self.references.append(row)
        if row["status"] not in ("exact", "case_difference"):
            severity = "warning" if row["status"] == "missing_loose" else "error"
            self.issue("resource_" + row["status"], source, pointer, value, severity)
        return row

    def document(self, relative, version, key):
        ref = self.reference(relative, "", relative)
        if ref["status"] not in ("exact", "case_difference"):
            self.issue("definition_unavailable", relative, "", ref["status"])
            return []
        path = self.root / ref["matches"][0]
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeError) as error:
            self.issue("invalid_json", relative, "", str(error))
            return []
        self.documents.append(dict(path=relative, sha256=sha256(path)))
        if not isinstance(data, dict) or not whole(data.get("formatVersion"), 1, version):
            self.issue("unsupported_format", relative, "/formatVersion", f"expected 1..{version}")
            return []
        entries = data.get(key)
        if not isinstance(entries, list):
            self.issue("invalid_list", relative, "/" + key, "expected an array")
            return []
        return data

    def identity(self, family, value, source, pointer, allowed=None):
        if not isinstance(value, (str, tuple)) or not value or (allowed is not None and value not in allowed):
            self.issue("invalid_identity", source, pointer, value)
            return
        previous = self.identities[family].get(value)
        if previous:
            self.issue("duplicate_identity", source, pointer, dict(value=value, first=previous))
        else:
            self.identities[family][value] = dict(source=source, pointer=pointer)

    def folders(self, source, pointer, values):
        if not isinstance(values, list):
            self.issue("invalid_folders", source, pointer, "expected a list")
            return
        for index, value in enumerate(values):
            self.reference(source, f"{pointer}/{index}", value, base="Data", kind="directory")

    def model(self, source, pointer, entry, require_folders=False):
        if not isinstance(entry, dict):
            self.issue("invalid_entry", source, pointer, "expected an object")
            return
        self.reference(source, pointer + "/file", entry.get("file"), suffix=".bmd")
        folders = entry.get("textureFolders", [])
        if require_folders and not folders:
            self.issue("invalid_folders", source, pointer + "/textureFolders", "one or more required")
        self.folders(source, pointer + "/textureFolders", folders)

    def maps(self, source, pointer, entries):
        if not isinstance(entries, list):
            self.issue("invalid_maps", source, pointer, entries)
            return
        for index, entry in enumerate(entries):
            valid = whole(entry, 0, self.limits["map"])
            if isinstance(entry, dict) and set(entry) == {"map", "stage"}:
                valid = whole(entry["map"], 0, self.limits["map"]) and whole(entry["stage"], 1, self.limits["stage"])
            row = dict(source=source, pointer=f"{pointer}/{index}", value=entry, valid=valid)
            self.map_refs.append(row)
            if not valid:
                self.issue("invalid_map_ref", source, row["pointer"], entry)

    def texture(self, source, pointer, name, folders):
        # The item/monster texture contract stores jpg as OZJ, tga as OZT.
        if isinstance(name, str) and name.startswith("hid"):
            return
        if not isinstance(folders, list):
            self.issue("invalid_folders", source, pointer, "expected a list")
            return
        extension = Path(name).suffix.lower() if isinstance(name, str) else ""
        stored = {".jpg": ".OZJ", ".tga": ".OZT"}.get(extension)
        if not stored:
            self.issue("unresolved_texture_type", source, pointer, name, "warning")
            return
        value = name[:-len(extension)] + stored
        choices = ["/".join(["Data", folder, value]) for folder in folders if valid_path(folder)]
        for choice in choices:
            status, _ = self.resolve(choice, "file")
            if status in ("exact", "case_difference"):
                self.reference(source, pointer, choice)
                return
        self.reference(source, pointer, choices[0] if choices else None)
        self.references[-1]["searched_paths"] = choices

    def audit_monsters(self):
        source = "Data/Monsters/Models.json"
        data = self.document(source, 2, "models")
        for index, entry in enumerate(data.get("models", []) if data else []):
            pointer = f"/models/{index}"
            if not isinstance(entry, dict):
                self.model(source, pointer, entry)
                continue
            self.identity("monster_slot", entry.get("slot"), source, pointer + "/slot", self.symbols["monster"])
            self.model(source, pointer, entry, True)
            self._monster_extras(source, pointer, entry)

    def _monster_extras(self, source, pointer, entry):
        for index, part in enumerate(self.object_list(source, pointer, entry, "parts")):
            self.model(source, f"{pointer}/parts/{index}", part, True)
            if isinstance(part, dict) and "maps" in part:
                self.maps(source, f"{pointer}/parts/{index}/maps", part["maps"])
        for index, variant in enumerate(self.object_list(source, pointer, entry, "mapTextureFolders")):
            self.folders(source, f"{pointer}/mapTextureFolders/{index}/folders", variant.get("folders"))
            self.maps(source, f"{pointer}/mapTextureFolders/{index}/maps", variant.get("maps"))
        names = entry.get("textureNames", {})
        if not isinstance(names, dict):
            self.issue("invalid_texture_names", source, pointer + "/textureNames", "expected an object")
            names = {}
        for mesh, name in names.items():
            self.texture(source, pointer + "/textureNames/" + mesh, name, entry.get("textureFolders", []))
        for index, bitmap in enumerate(self.object_list(source, pointer, entry, "bitmaps")):
            file = bitmap.get("file")
            folder = str(Path(file).parent) if isinstance(file, str) else ""
            self.texture(source, f"{pointer}/bitmaps/{index}/file", Path(file).name if isinstance(file, str) else file, [folder])

    def object_list(self, source, pointer, entry, key):
        values = entry.get(key, [])
        if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
            self.issue("invalid_object_list", source, pointer + "/" + key, "expected a list of objects")
            return []
        return values

    def audit_items(self):
        paths = sorted(path for path, kind in self.kinds.items() if kind == "file" and
                       str(Path(path).parent) == "Data/Items/Models" and Path(path).suffix == ".json")
        if not paths:
            self.issue("definitions_missing", "Data/Items/Models", "", "no item model JSON files")
        shared, uses = {}, []
        for source in paths:
            data = self.document(source, 1, "models")
            if not data:
                continue
            is_shared = Path(source).name.lower() == "sharedmodels.json"
            group = data.get("group")
            if not is_shared and not whole(group, 0, self.limits["groups"] - 1):
                self.issue("invalid_group", source, "/group", group)
                continue
            self._item_entries(source, data["models"], group, is_shared, shared, uses)
        for source, pointer, name in uses:
            if not isinstance(name, str) or name not in shared:
                self.issue("undefined_shared_model", source, pointer + "/model", name)

    def _item_entries(self, source, entries, group, is_shared, shared, uses):
        for index, entry in enumerate(entries):
            pointer = f"/models/{index}"
            if not isinstance(entry, dict):
                self.issue("invalid_entry", source, pointer, "expected an object")
                continue
            if is_shared:
                name = entry.get("name")
                self.identity("shared_item_model", name, source, pointer + "/name")
                if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9]+", name):
                    self.issue("invalid_shared_name", source, pointer + "/name", name)
                if isinstance(name, str):
                    shared[name] = entry
                self.model(source, pointer, entry)
                continue
            number = entry.get("number")
            if not whole(number, 0, self.limits["numbers"] - 1):
                self.issue("invalid_item_number", source, pointer + "/number", number)
                continue
            self.identity("item", (group, number), source, pointer + "/number")
            if "model" not in entry:
                self.model(source, pointer, entry)
                continue
            uses.append((source, pointer, entry["model"]))
            forbidden = [key for key in ("file", "textureFolders", "noneBlendMeshes") if key in entry]
            if forbidden:
                self.issue("shared_model_override_forbidden", source, pointer, forbidden)

    def audit_sounds(self):
        source = "Data/Audio/SoundFiles.json"
        data = self.document(source, 1, "sounds")
        for index, entry in enumerate(data.get("sounds", []) if data else []):
            pointer = f"/sounds/{index}"
            if not isinstance(entry, dict):
                self.issue("invalid_entry", source, pointer, "expected an object")
                continue
            self.identity("sound", entry.get("id"), source, pointer + "/id", self.symbols["sound"])
            self.reference(source, pointer + "/file", entry.get("file"))

    def audit_monster_sounds(self):
        source = "Data/Monsters/Sounds.json"
        data = self.document(source, 1, "soundSets")
        loads = {}
        for index, entry in enumerate(data.get("soundSets", []) if data else []):
            pointer = f"/soundSets/{index}"
            if not isinstance(entry, dict):
                self.issue("invalid_entry", source, pointer, "expected an object")
                continue
            name = entry.get("name")
            self.identity("monster_sound_set", name, source, pointer + "/name")
            names = set()
            for number, sound in enumerate(self.object_list(source, pointer, entry, "sounds")):
                field = f"{pointer}/sounds/{number}"
                self.reference(source, field + "/file", sound.get("file"))
                self._monster_sound_id(source, field, sound, name, loads, names)
            for number, event in enumerate(self.object_list(source, pointer, entry, "soundEvents")):
                choices = event.get("sounds", [])
                if not isinstance(choices, list):
                    self.issue("invalid_sound_choices", source, f"{pointer}/soundEvents/{number}/sounds", choices)
                    continue
                for choice in choices:
                    if not isinstance(choice, str) or (choice not in names and choice not in self.symbols["monster_sound"]):
                        self.issue("undefined_monster_sound", source, f"{pointer}/soundEvents/{number}/sounds", choice)
            if "maps" in entry:
                self.maps(source, pointer + "/maps", entry["maps"])

    def _monster_sound_id(self, source, pointer, sound, set_name, loads, names):
        sound_id = sound.get("id", "")
        name = sound_id or sound.get("file")
        if isinstance(name, str):
            if name in names:
                self.issue("duplicate_sound_name", source, pointer, name)
            names.add(name)
        if not sound_id:
            return
        if not isinstance(sound_id, str) or sound_id not in self.symbols["monster_sound"]:
            self.issue("invalid_monster_sound_id", source, pointer + "/id", sound_id)
            return
        file = sound.get("file")
        previous = loads.get(sound_id)
        if previous and previous[0] != set_name and isinstance(file, str) and previous[1].lower() != file.lower():
            self.issue("conflicting_monster_sound_id", source, pointer + "/id",
                       dict(id=sound_id, first_set=previous[0], first_file=previous[1], file=file))
        if isinstance(file, str):
            loads.setdefault(sound_id, (set_name, file))

    def audit_map_sounds(self):
        source = "Data/Maps/ObjectSounds.json"
        data = self.document(source, 1, "objectSounds")
        for index, entry in enumerate(data.get("objectSounds", []) if data else []):
            pointer = f"/objectSounds/{index}"
            if not isinstance(entry, dict):
                self.issue("invalid_entry", source, pointer, "expected an object")
                continue
            self.maps(source, pointer + "/maps", entry.get("maps"))
            if entry.get("maps") == []:
                self.issue("invalid_maps", source, pointer + "/maps", "at least one map required")
            objects = entry.get("objects")
            if objects is not None and (not isinstance(objects, list) or not objects or
                                       any(not whole(value, 0, self.limits["object"]) for value in objects)):
                self.issue("invalid_object_types", source, pointer + "/objects", objects)
            elif objects is not None and len(objects) != len(set(objects)):
                self.issue("duplicate_object_type", source, pointer + "/objects", objects)
            sound = entry.get("sound")
            self.reference(source, pointer + "/sound/file", sound.get("file") if isinstance(sound, dict) else None)

    def audit_replacements(self):
        source = "Data/Models/ModelFiles.json"
        data = self.document(source, 1, "models")
        for index, entry in enumerate(data.get("models", []) if data else []):
            pointer = f"/models/{index}"
            if not isinstance(entry, dict):
                self.issue("invalid_entry", source, pointer, "expected an object")
                continue
            self.identity("replacement", entry.get("model"), source, pointer + "/model", self.symbols["replacement"])
            self.reference(source, pointer + "/file", entry.get("file"), base="Data")

    def run(self):
        self.audit_replacements()
        self.audit_items()
        self.audit_monsters()
        self.audit_sounds()
        self.audit_monster_sounds()
        self.audit_map_sounds()
        return {
            "status": "static-reference-audit-only", "candidate": str(self.root),
            "summary": {
                "references": dict(collections.Counter(row["status"] for row in self.references)),
                "issues": dict(collections.Counter(row["code"] for row in self.issues)),
                "identities": {key: len(value) for key, value in self.identities.items()},
                "documents": len(self.documents), "map_references": len(self.map_refs),
            },
            "documents": self.documents, "references": self.references,
            "issues": self.issues, "map_references": self.map_refs, "limitations": LIMITATIONS,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=SOURCE_ROOT)
    parser.add_argument("--bmd-inventory", type=Path,
                        help="join an existing BMD JSONL inventory; output a separate model-texture audit")
    args = parser.parse_args()
    candidate, output = args.candidate.resolve(), args.output.resolve()
    if not candidate.is_dir() or output == candidate or candidate in output.parents:
        parser.error("candidate must exist and output must be outside the candidate")
    symbols, limits, evidence = source_contract(args.source.resolve())
    audit = CandidateAudit(candidate, symbols, limits)
    report = audit.run()
    if args.bmd_inventory:
        from model_texture_audit import ModelTextureAudit
        references = report
        report = ModelTextureAudit(audit, args.bmd_inventory.resolve(), args.source.resolve()).run()
        report.update(candidate=str(candidate), documents=references["documents"],
                      definition_issues=references["issues"])
    report.update(source_root=str(args.source.resolve()), source_contract=evidence, limits=limits)
    manifest = candidate / "asset-manifest.json"
    if manifest.is_file() and not manifest.is_symlink():
        report["candidate_manifest_sha256"] = sha256(manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
