#!/usr/bin/env python3
"""Apply or verify mainland equipment names without changing item mechanics.

Uses the reviewed game-number manifest, not website row indices.
Ancient BMD records retain every byte outside the 64-byte name and checksum.
"""
import argparse
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name("mainland-equipment-names.json")
SET_RECORD_COUNT = 64
SET_RECORD_SIZE = 110
SET_NAME_SIZE = 64
SET_CHECKSUM_KEY = 0xA2F1
BMD_XOR_KEY = (0xFC, 0xCF, 0xAB)
UINT32_MASK = 0xFFFFFFFF


def checksum(data):
    """Match the client data loader's unsigned 32-bit checksum."""
    result = SET_CHECKSUM_KEY << 9
    for offset in range(0, len(data) - 3, 4):
        value = struct.unpack_from("<I", data, offset)[0]
        if (offset // 4 + SET_CHECKSUM_KEY) % 2:
            result = (result + value) & UINT32_MASK
        else:
            result ^= value
        if offset % 16 == 0:
            result ^= ((SET_CHECKSUM_KEY + result) & UINT32_MASK) >> ((offset // 4) % 8 + 1)
    return result


def convert(data):
    return bytes(value ^ BMD_XOR_KEY[index % len(BMD_XOR_KEY)] for index, value in enumerate(data))


def normalize_sets(path, prefixes, check):
    original = path.read_bytes()
    expected_size = SET_RECORD_COUNT * SET_RECORD_SIZE + 4
    if len(original) != expected_size:
        raise ValueError(f"Unexpected ancient set size: {path}")
    if checksum(original[:-4]) != struct.unpack_from("<I", original, len(original) - 4)[0]:
        raise ValueError(f"Ancient set checksum mismatch: {path}")
    output = bytearray(original)
    changes = []
    for index, entry in prefixes.items():
        offset = int(index) * SET_RECORD_SIZE
        before = convert(original[offset:offset + SET_RECORD_SIZE])
        old = before[:SET_NAME_SIZE].split(b"\0", 1)[0].decode("utf-8")
        if old == entry["name"]:
            continue
        if check:
            raise ValueError(f"Ancient set {index}: {old} != {entry['name']}")
        encoded = entry["name"].encode("utf-8")
        if len(encoded) >= SET_NAME_SIZE:
            raise ValueError(f"Ancient set name too long: {index}")
        after = encoded.ljust(SET_NAME_SIZE, b"\0") + before[SET_NAME_SIZE:]
        assert after[SET_NAME_SIZE:] == before[SET_NAME_SIZE:]
        output[offset:offset + SET_RECORD_SIZE] = convert(after)
        changes.append({"index": int(index), "old": old, "name": entry["name"]})
    struct.pack_into("<I", output, len(output) - 4, checksum(output[:-4]))
    if output != original and not check:
        path.write_bytes(output)
    return changes


def normalize_items(data_root, manifest, check):
    changes = 0
    for path in sorted((data_root / "Items").glob("Group*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        desired = {int(row["key"].split("/")[1]): row["name"] for row in manifest["items"]
                   if int(row["key"].split("/")[0]) == data["group"]}
        dirty = False
        for item in data["items"]:
            if item["number"] in desired and item["name"]["zh-CN"] != desired[item["number"]]:
                if check:
                    raise ValueError(f"Item name mismatch: {data['group']}/{item['number']}")
                item["name"]["zh-CN"] = desired[item["number"]]
                dirty = True
                changes += 1
        if dirty:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT / "src/bin/Data")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = normalize_items(args.data_root, manifest, args.check)
    sets = normalize_sets(args.data_root / "Local/Eng/itemsetoption_eng.bmd", manifest["ancientPrefixes"], args.check)
    print(json.dumps({"verifiedItems": len(manifest["items"]), "changedItems": items,
                      "verifiedSetPrefixes": len(manifest["ancientPrefixes"]), "changedSetPrefixes": sets},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
