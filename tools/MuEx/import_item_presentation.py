"""Merge reviewed item presentation records into an offline MuMain asset tree."""

import hashlib
import json
import math
import re
from collections import defaultdict
from pathlib import Path, PurePosixPath


LEGACY_GROUP_LIMIT = 16
GROUP_LIMIT = 32
NUMBER_LIMIT = 512
ADDITIONAL_EQUIPMENT_SLOTS = {"mount", "leftEarring", "rightEarring", "flag"}
CHARACTER_CLASSES = {"darkWizard", "darkKnight", "fairyElf", "magicGladiator", "darkLord", "summoner", "rageFighter"}
CATALOG_PATH = re.compile(r"data/items/(models/)?group([0-9]{2})_[^/]+\.json")


def integer(value, minimum, maximum):
    return type(value) is int and minimum <= value <= maximum


def finite_numbers(value, count):
    if not isinstance(value, list) or len(value) != count:
        return False
    try:
        return all(type(number) in (int, float) and math.isfinite(number) for number in value)
    except OverflowError:
        return False


def asset(reference, extensions, merged):
    if not isinstance(reference, dict) or set(reference) != {"file", "sha256"}:
        raise ValueError("An item presentation asset requires a file path and hash")
    relative = reference["file"]
    if not isinstance(relative, str):
        raise ValueError("Item presentation asset path must be a string")
    path = merged.get(relative.casefold())
    if (path is None or not path["path"].startswith("Data/")
            or PurePosixPath(relative).suffix.lower() not in extensions or path["sha256"] != reference["sha256"]):
        raise ValueError(f"Missing or different item presentation asset: {relative}")
    return path["path"]


def valid_inventory(inventory):
    if not isinstance(inventory, dict):
        return False
    if set(inventory) == {"visible"}:
        return inventory["visible"] is False
    return (set(inventory) == {"anchor", "rotation", "scale"}
            and finite_numbers(inventory["anchor"], 2)
            and finite_numbers(inventory["rotation"], 3)
            and finite_numbers([inventory["scale"]], 1)
            and inventory["scale"] > 0)


def prepare_entry(entry, merged):
    required = {"group", "number", "name", "width", "height", "model", "textures", "inventory"}
    equipment = {"slot", "classRequirements"}
    if not isinstance(entry, dict) or set(entry) - {"renderStyle"} not in (required, required | equipment):
        raise ValueError("Invalid item presentation entry fields")
    group, number = entry["group"], entry["number"]
    if not integer(group, 0, GROUP_LIMIT - 1) or not integer(number, 0, NUMBER_LIMIT - 1):
        raise ValueError(f"Unsupported item presentation identity: {group}:{number}")
    if not all(integer(entry[key], 1, 255) for key in ("width", "height")):
        raise ValueError(f"Invalid inventory size for {group}:{number}")
    names = entry["name"]
    if (not isinstance(names, dict) or not names.get("en")
            or any(not isinstance(name, str) or not name.strip() or "\0" in name for name in names.values())):
        raise ValueError(f"Missing display name for {group}:{number}")
    inventory = entry["inventory"]
    if not valid_inventory(inventory):
        raise ValueError(f"Invalid inventory transform for {group}:{number}")
    item = {key: entry[key] for key in ("number", "name", "width", "height")}
    if equipment <= entry.keys():
        slot, classes = entry["slot"], entry["classRequirements"]
        if (group < LEGACY_GROUP_LIMIT or not isinstance(slot, str) or slot not in ADDITIONAL_EQUIPMENT_SLOTS
                or not isinstance(classes, dict) or not classes or not classes.keys() <= CHARACTER_CLASSES
                or any(not integer(stage, 1, 3) for stage in classes.values())):
            raise ValueError(f"Invalid additional equipment configuration for {group}:{number}")
        item.update(slot=slot, classRequirements=classes)
    model = prepare_model(number, entry["model"], entry["textures"], inventory, merged)
    if "renderStyle" in entry:
        style = entry["renderStyle"]
        if not isinstance(style, str) or not re.fullmatch(r"[a-z][a-zA-Z0-9]*", style):
            raise ValueError(f"Invalid render style for {group}:{number}")
        model["renderStyle"] = style
    return group, item, model


def prepare_model(number, reference, textures, inventory, merged):
    if not isinstance(textures, list) or not textures:
        raise ValueError("An item presentation entry requires texture paths and hashes")
    model_path = asset(reference, {".bmd"}, merged)
    folders = []
    for texture in textures:
        selected = asset(texture, {".ozj", ".ozt"}, merged)
        folder = PurePosixPath(selected).parent.relative_to("Data").as_posix()
        if folder not in folders:
            folders.append(folder)
    return {"number": number, "file": model_path, "textureFolders": folders, "inventory": inventory}


def parse_entries(content, merged):
    document = json.loads(content)
    if (not isinstance(document, dict) or set(document) != {"formatVersion", "items"}
            or not integer(document["formatVersion"], 1, 1)
            or not isinstance(document["items"], list) or not document["items"]):
        raise ValueError("Expected a non-empty item presentation manifest with formatVersion 1")
    entries = defaultdict(list)
    seen = set()
    for entry in document["items"]:
        group, item, model = prepare_entry(entry, merged)
        identity = (group, item["number"])
        if identity in seen:
            raise ValueError(f"Repeated item presentation identity: {identity[0]}:{identity[1]}")
        seen.add(identity)
        entries[False, group].append(item)
        entries[True, group].append(model)
    return entries


def catalog_sources(merged, required):
    found = {}
    for key, row in merged.items():
        match = CATALOG_PATH.fullmatch(key)
        if not match:
            continue
        identity = (bool(match[1]), int(match[2]))
        if identity in required:
            if identity in found:
                raise ValueError(f"Multiple base catalog files for group {identity[1]}")
            found[identity] = row
    if missing := {identity for identity in required.keys() - found.keys() if identity[1] < LEGACY_GROUP_LIMIT}:
        raise ValueError(f"Missing base item catalog: {sorted(missing)}")
    return found


def read_catalog(source, section, group):
    if source is None:
        return {"formatVersion": 1, "group": group, section: []}
    content = Path(source["source_path"]).read_bytes()
    if hashlib.sha256(content).hexdigest() != source["sha256"]:
        raise ValueError(f"Base catalog changed during assembly: {source['path']}")
    catalog = json.loads(content)
    if (not isinstance(catalog, dict) or catalog.get("formatVersion") != 1
            or catalog.get("group") != group or not isinstance(catalog.get(section), list)):
        raise ValueError(f"Invalid base item catalog: {source['path']}")
    return catalog


def merge_catalog(catalog, entries, section, path):
    original = catalog[section]
    if any(not isinstance(row, dict) or not integer(row.get("number"), 0, NUMBER_LIMIT - 1)
           for row in original):
        raise ValueError(f"Invalid item number in base catalog: {path}")
    numbers = {row["number"] for row in original}
    if len(numbers) != len(original) or numbers.intersection(row["number"] for row in entries):
        raise ValueError(f"Repeated item number in {path}")
    catalog[section] = sorted(original + entries, key=lambda row: row["number"])
    return (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def prepare_item_presentation(input_path, merged):
    content = input_path.read_bytes()
    input_hash = hashlib.sha256(content).hexdigest()
    entries = parse_entries(content, merged)
    sources = catalog_sources(merged, entries)
    resources, records = {}, []
    for (models, group), additions in sorted(entries.items()):
        original = sources.get((models, group))
        section = "models" if models else "items"
        directory = "Data/Items/Models" if models else "Data/Items"
        path = original["path"] if original else f"{directory}/Group{group:02d}_Extended.json"
        catalog = read_catalog(original, section, group)
        data = merge_catalog(catalog, additions, section, path)
        output_hash = hashlib.sha256(data).hexdigest()
        resources[path] = data
        records.append({"path": path, "base_sha256": original["sha256"] if original else None, "sha256": output_hash})
    for record in records:
        path = record["path"]
        merged[path.casefold()] = dict(
            source="reviewed-item-presentation", source_path=str(input_path), path=path,
            source_sha256=input_hash, base_sha256=record["base_sha256"],
            bytes=len(resources[path]), sha256=record["sha256"],
        )
    return resources, {
        "source": str(input_path), "source_sha256": input_hash, "catalogs": records,
        "items": sum(len(items) for (models, _), items in entries.items() if not models),
    }
