"""Join existing BMD observations to candidate JSON without decrypting models."""

import collections
import hashlib
import json
from pathlib import Path


CONTRACT_FILES = (
    "src/source/Data/DataHandler/LoadData.cpp",
    "src/source/Data/DataHandler/ItemData/ItemModelLoader.cpp",
    "src/source/Data/DataHandler/MonsterData/MonsterModelLoader.cpp",
    "src/source/Data/GameData/ItemData/ItemTextureFiles.cpp",
    "src/source/Render/Sprites/GlobalBitmap.cpp",
    "src/source/Render/Sprites/TextureScript.cpp",
    "src/source/Render/Models/ZzzBMD.cpp",
)
LIMITATIONS = [
    "Only JSON model definitions audited by audit_candidate.py are joined, not hard-coded map/player/effect models.",
    "An inventory body is reused only for one unique full path and the current candidate's exact SHA-256.",
    "Does not decrypt, decode or execute BMD files; inventory structural success is not visual correctness.",
    "A present loose texture is a path-existence result, not a successful image decoder or GPU result.",
    "A texture absent from declared folders can come from UseLoadedTexture or an active texture pack; outcome is unknown.",
    "Possible fallback paths only enumerate basename matches; none establishes load order, selection or runtime presence.",
    "Skin/hair/level names mark loaded bitmap metadata; they do not bypass texture file loading in OpenModelTextures.",
    "All declared monster map-folder branches are checked; earlier matching branches take precedence at runtime.",
    "Part slot/effect availability, load ordering, shared state, runtime texture changes and rendering overrides remain unknown.",
    "General glTF replacement textures, embedded images and LOD files require a separate format-aware audit.",
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_inventory(path):
    rows = collections.defaultdict(list)
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get("path"), str):
                raise ValueError(f"invalid BMD inventory row {number}")
            row["inventory_line"] = number
            rows[row["path"].lower()].append(row)
    return rows


def context(source, pointer, entry, family, **details):
    return dict(source=source, pointer=pointer, family=family, file=entry.get("file"),
                folders=entry.get("textureFolders", []), overrides=entry.get("textureNames", {}), **details)


def collect_contexts(audit):
    """Keep source definitions and shared users explicit rather than invent model IDs."""
    contexts, shared, users = [], [], collections.defaultdict(list)
    for document in audit.documents:
        source = document["path"]
        status, matches = audit.resolve(source, "file")
        if status not in ("exact", "case_difference"):
            continue
        data = json.loads((audit.root / matches[0]).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("models", []), list):
            continue
        for index, entry in enumerate(data.get("models", [])):
            if not isinstance(entry, dict):
                continue
            pointer = f"/models/{index}"
            if source == "Data/Monsters/Models.json":
                item = context(source, pointer, entry, "monster", identity=entry.get("slot"),
                               map_variants=entry.get("mapTextureFolders", []))
                contexts.append(item)
                parts = entry.get("parts", [])
                for part_number, part in enumerate(parts if isinstance(parts, list) else []):
                    if isinstance(part, dict):
                        contexts.append(context(source, f"{pointer}/parts/{part_number}", part, "monster_part",
                                                identity=part.get("slot", part.get("effect")),
                                                parent=entry.get("slot"), maps=part.get("maps", [])))
            elif str(Path(source).parent) == "Data/Items/Models":
                if Path(source).name.lower() == "sharedmodels.json":
                    shared.append(context(source, pointer, entry, "shared_item", identity=entry.get("name")))
                elif "model" in entry and isinstance(entry["model"], str):
                    users[entry["model"]].append(dict(source=source, pointer=pointer, group=data.get("group"),
                                                     number=entry.get("number")))
                else:
                    contexts.append(context(source, pointer, entry, "item", identity=[data.get("group"), entry.get("number")]))
            elif source == "Data/Models/ModelFiles.json":
                contexts.append(context(source, pointer, entry, "replacement", identity=entry.get("model")))
    for item in shared:
        item["users"] = users.pop(item["identity"], []) if isinstance(item["identity"], str) else []
        contexts.append(item)
    unresolved = [dict(shared_name=name, users=values) for name, values in users.items()]
    return contexts, unresolved


def decode_texture_name(mesh, overrides):
    """The loader reads Textures[i], and overrides use that same mesh ordinal."""
    key = str(mesh["index"])
    if key in overrides:
        text = overrides[key]
        if not isinstance(text, str) or "\0" in text or len(text.encode("utf-8")) > 31:
            return None, "invalid_json_override"
        return text, "json_override"
    name = mesh.get("texture_name", {})
    try:
        raw = bytes.fromhex(name["raw_hex"])
        if len(raw) != 32 or b"\0" not in raw:
            return None, "nonterminated_or_invalid_name"
        return raw.split(b"\0", 1)[0].decode("utf-8"), "bmd_raw_utf8"
    except (KeyError, TypeError, ValueError, UnicodeError):
        return None, "invalid_utf8_or_inventory_name"


class ModelTextureAudit:
    def __init__(self, audit, inventory, source_root=None):
        self.audit = audit
        self.inventory = load_inventory(inventory)
        self.inventory_path = inventory
        self.source_root = source_root or Path(__file__).resolve().parents[2]
        self.fallbacks = collections.defaultdict(list)
        for relative, kind in audit.kinds.items():
            if kind == "file":
                self.fallbacks[Path(relative).name.lower()].append(relative)
        self.models, self.textures = [], []

    def body(self, item):
        file = item["file"]
        if not isinstance(file, str):
            return None, "unknown_invalid_model_path"
        status, matches = self.audit.resolve(file, "file")
        item["candidate_resolution"] = status
        if status not in ("exact", "case_difference"):
            return None, "unknown_model_not_available"
        actual = matches[0]
        item["candidate_path"] = actual
        item["candidate_sha256"] = digest(self.audit.root / actual)
        rows = self.inventory.get(actual.lower(), [])
        if len(rows) != 1:
            return None, "unknown_inventory_ambiguous" if rows else "unknown_no_inventory_body"
        observation = rows[0]
        item["inventory_path"] = observation["path"]
        item["inventory_line"] = observation["inventory_line"]
        item["inventory_source_sha256"] = observation.get("sha256")
        if (observation.get("sha256") != item["candidate_sha256"] or
                observation.get("source_hash_after") != observation.get("sha256")):
            return None, "unknown_inventory_hash_mismatch"
        body = observation.get("body", {})
        if not isinstance(body, dict) or observation.get("status") != "success" or body.get("status") != "success" or body.get("issues"):
            return None, "unknown_inventory_body_not_clean"
        meshes = body.get("meshes")
        count = body.get("counts", {}).get("meshes")
        if not isinstance(meshes, list) or count != len(meshes) or any(
                not isinstance(mesh, dict) or mesh.get("index") != number for number, mesh in enumerate(meshes)):
            return None, "unknown_inventory_mesh_coverage"
        return body, "body_matched"

    def branches(self, item):
        branches = [dict(name="default", folders=item["folders"])]
        for index, variant in enumerate(item.get("map_variants", []) or []):
            if isinstance(variant, dict):
                branches.append(dict(name=f"map_variant_{index}", folders=variant.get("folders"),
                                     maps=variant.get("maps"), earlier_variants_take_precedence=True))
        return branches

    def texture(self, item, branch, mesh):
        row = dict(source=item["source"], pointer=item["pointer"], family=item["family"],
                   model=item["file"], identity=item["identity"], mesh=mesh["index"],
                   serialized_texture_index=mesh.get("texture_index"), branch=branch)
        name, origin = decode_texture_name(mesh, item["overrides"])
        row.update(texture_name=name, name_origin=origin)
        if name is None:
            row["status"] = "unknown_texture_name"
        elif not isinstance(branch["folders"], list):
            row["status"] = "unknown_invalid_folders"
        elif not branch["folders"]:
            row["status"] = "not_loaded_no_folders"
        elif name.startswith("hid"):
            row["status"] = "hidden_texture"
        else:
            self.lookup_texture(row, name, branch["folders"])
        self.textures.append(row)

    def lookup_texture(self, row, name, folders):
        row["marks_skin"] = name.startswith("ski") or name.lower().startswith("level")
        row["marks_hair"] = name.startswith("hair")
        if not isinstance(folders, list) or not isinstance(name, str) or not self._safe_name(name):
            row["status"] = "unknown_invalid_name_or_folders"
            return
        suffix = Path(name).suffix.lower()
        extension = {".jpg": ".OZJ", ".tga": ".OZT"}.get(suffix)
        if extension is None:
            row["status"] = "unsupported_item_texture_type" if row["family"] in ("item", "shared_item") else "unknown_texture_extension"
            return
        stored = name[:-len(suffix)] + extension
        searches = []
        for folder in folders:
            if not isinstance(folder, str) or not self._safe_name(folder):
                row["status"] = "unknown_invalid_name_or_folders"
                return
            relative = f"Data/{folder}/{stored}"
            status, matches = self.audit.resolve(relative, "file")
            searches.append(dict(requested=relative, status=status, matches=matches))
            if status in ("exact", "case_difference"):
                row.update(status="loose_reference_present", first_present_loose_path=matches[0],
                           path_case_difference=status == "case_difference", searches=searches)
                return
        row.update(status="unknown_runtime_fallback_or_pack", searches=searches,
                   possible_loaded_fallback_paths=self.fallbacks.get(Path(stored).name.lower(), []))

    @staticmethod
    def _safe_name(name):
        return bool(name) and "\0" not in name and "\\" not in name and ":" not in name and not name.startswith("/") and all(
            part and part not in (".", "..") for part in name.split("/"))

    def run(self):
        contexts, unresolved = collect_contexts(self.audit)
        for item in contexts:
            self.models.append(item)
            problems = self.definition_problems(item)
            if problems:
                item.update(status="unknown_definition_errors", definition_errors=problems)
                continue
            if item["family"] == "replacement":
                item["status"] = "unknown_gltf_replacement_textures"
                continue
            body, item["status"] = self.body(item)
            if body is None:
                continue
            if not isinstance(item["overrides"], dict):
                item["status"] = "unknown_invalid_json_overrides"
                continue
            if not self.normalize_overrides(item):
                item["status"] = "unknown_ambiguous_json_overrides"
                continue
            for branch in self.branches(item):
                for mesh in body["meshes"]:
                    self.texture(item, branch, mesh)
        return dict(status="static-model-texture-audit-only", models=self.models, textures=self.textures,
                    unresolved_shared_users=unresolved, limitations=LIMITATIONS,
                    inventory=dict(path=str(self.inventory_path), sha256=digest(self.inventory_path),
                                   records=sum(map(len, self.inventory.values()))),
                    summary=dict(model_contexts=len(self.models),
                        matched_unique_model_paths=len({item["candidate_path"] for item in self.models
                                                        if item["status"] == "body_matched"}),
                        model_statuses=dict(collections.Counter(
                        item["status"] for item in self.models)), texture_branches=len(self.textures),
                        texture_statuses=dict(collections.Counter(row["status"] for row in self.textures))),
                    extra_source_contract=[dict(path=path, sha256=digest(self.source_root / path))
                                           for path in CONTRACT_FILES])

    def definition_problems(self, item):
        problems = []
        for issue in self.audit.issues:
            if issue["source"] != item["source"] or issue["severity"] != "error":
                continue
            pointer = issue["pointer"]
            if pointer in ("", "/formatVersion", "/models", "/group") or pointer.startswith(item["pointer"] + "/") or pointer == item["pointer"]:
                problems.append(issue)
        return problems

    @staticmethod
    def normalize_overrides(item):
        normalized = {}
        for key, value in item["overrides"].items():
            if not key.isascii() or not key.isdigit() or not 0 <= int(key) <= 49:
                return False
            canonical = str(int(key))
            if canonical in normalized:
                return False
            normalized[canonical] = value
        item["overrides"] = normalized
        return True
