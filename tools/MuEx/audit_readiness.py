#!/usr/bin/env python3
"""Check source-declared bundled fonts, look documents and map banner assets."""

import argparse
import collections
import json
import math
import re
import subprocess
from pathlib import Path

from audit_candidate import CandidateAudit, sha256


SOURCE_ROOT = Path(__file__).resolve().parents[2]
FONT_SOURCES = (
    "src/source/Core/Platform/BundledFonts.h",
    "src/source/Render/RmlUi/RmlUiRuntime.cpp",
)
SOURCE_CONTRACT = FONT_SOURCES + (
    "src/source/Render/Text/SdlTtfFontSet.cpp",
    "src/source/Data/GameData/MapData/LookProfile.h",
    "src/source/Data/GameData/MapData/LightMood.h",
    "src/source/Render/Look/LookProfileSetting.cpp",
    "src/source/UI/HUD/MapNameOrnament.cpp",
    "src/source/UI/HUD/MapNameOrnament.h",
    "src/source/UI/HUD/UIMapName.cpp",
    "src/source/Render/RmlUi/RmlUiRenderInterface.cpp",
    "src/source/Render/Sprites/GlobalBitmapLoad.cpp",
)


def string_constant(text, name):
    match = re.search(r"\b" + re.escape(name) + r'\s*=\s*"([^"\n]+)"', text)
    if not match:
        raise ValueError(f"source contract constant missing: {name}")
    return match[1]


def font_references(source_root):
    paths = collections.defaultdict(list)
    for source in FONT_SOURCES:
        for number, line in enumerate((source_root / source).read_text().splitlines(), 1):
            for path in re.findall(r'"(fonts/[^"\n]+\.(?:ttf|otf))"', line):
                paths[path].append(dict(source=source, line=number))
    if not paths:
        raise ValueError("source contract contains no bundled font paths")
    return paths


def tracked_font_package(source_root):
    """Use the Git tree, so a sparse checkout cannot hide absent package files."""
    prefix = "src/bin/"
    result = subprocess.run(["git", "-C", str(source_root), "ls-tree", "-r", "--name-only", "HEAD", "--", prefix + "fonts/"],
                            capture_output=True, text=True, check=False)
    if result.returncode:
        return None
    return [name[len(prefix):] for name in result.stdout.splitlines() if name.startswith(prefix)]


def valid_placement(value):
    if not isinstance(value, dict):
        return False
    for key in ("x", "y", "width", "height"):
        number = value.get(key)
        if type(number) not in (int, float) or not math.isfinite(number):
            return False
        if key in ("width", "height") and number <= 0:
            return False
    return True


class ReadinessAudit:
    def __init__(self, candidate, source_root):
        self.audit = CandidateAudit(candidate, {}, {})
        self.source_root = source_root
        self.fonts, self.packaging, self.maps, self.documents = [], [], [], []
        self.texts = {path: (source_root / path).read_text() for path in SOURCE_CONTRACT}

    def fonts_and_package(self):
        for path, declarations in sorted(font_references(self.source_root).items()):
            row = self.audit.reference(declarations[0]["source"], "", path)
            self.fonts.append(dict(path=path, status=row["status"], declarations=declarations))
        package = tracked_font_package(self.source_root)
        if package is None:
            self.audit.issue("unknown_font_package", "", "", "source checkout has no readable Git font tree", "warning")
            return
        for path in package:
            row = self.audit.reference("Git HEAD:src/bin/fonts", "", path)
            source = self.source_root / "src/bin" / path
            self.packaging.append(dict(path=path, candidate_status=row["status"],
                                       source_exists=source.is_file() and not source.is_symlink(),
                                       font_face=Path(path).suffix.lower() in (".otf", ".ttf")))

    def read_json(self, path, source):
        reference = self.audit.reference(source, "", path)
        if reference["status"] not in ("exact", "case_difference"):
            return None
        file = self.audit.root / reference["matches"][0]
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
        except (ValueError, UnicodeError) as error:
            self.audit.issue("invalid_json", path, "", str(error))
            return None
        self.documents.append(dict(path=path, sha256=sha256(file)))
        if not isinstance(data, dict):
            self.audit.issue("invalid_json_root", path, "", "expected object")
            return None
        return data

    def look_documents(self):
        for source, constant in (("src/source/Data/GameData/MapData/LookProfile.h", "LookProfileFile"),
                                 ("src/source/Data/GameData/MapData/LightMood.h", "LightMoodFile")):
            path = string_constant(self.texts[source], constant)
            self.read_json(path, source)

    def ornaments(self):
        header = "src/source/UI/HUD/MapNameOrnament.h"
        implementation = "src/source/UI/HUD/MapNameOrnament.cpp"
        directory = string_constant(self.texts[header], "OrnamentDirectory")
        layout_path = directory + "/" + string_constant(self.texts[implementation], "LayoutFile")
        maps_path = directory + "/" + string_constant(self.texts[implementation], "MapIconsFile")
        layout, maps = self.read_json(layout_path, implementation), self.read_json(maps_path, implementation)
        if layout is None or maps is None:
            return
        icons, mappings = layout.get("icons"), maps.get("maps")
        if not isinstance(icons, dict) or not isinstance(mappings, list):
            self.audit.issue("invalid_ornament_documents", maps_path, "", "expected layout.icons object and maps array")
            return
        self.icon_references(directory, layout_path, maps_path, icons, mappings)
        rml = "Data/Interface/RmlUi/map_name.rml"
        reference = self.audit.reference("src/source/UI/HUD/UIMapName.cpp", "", rml)
        if reference["status"] in ("exact", "case_difference"):
            path = self.audit.root / reference["matches"][0]
            self.documents.append(dict(path=rml, sha256=sha256(path)))
            for texture in re.findall(r'\bsrc="(/' + re.escape(directory) + r'/[^"\n]+\.tga)"', path.read_text()):
                self.audit.reference(rml, "/img/src", texture[1:-4] + ".OZT")

    def icon_references(self, directory, layout_path, maps_path, icons, mappings):
        used = set()
        for index, entry in enumerate(mappings):
            pointer = f"/maps/{index}"
            if not isinstance(entry, dict) or type(entry.get("map")) is not int or not -(2**31) <= entry["map"] < 2**31:
                self.audit.issue("ignored_ornament_mapping", maps_path, pointer, "map is not a native int", "warning")
                continue
            image = entry.get("icon")
            if not isinstance(image, str) or image not in icons or not valid_placement(icons[image]):
                self.audit.issue("ignored_ornament_mapping", maps_path, pointer, "icon has no valid layout placement", "warning")
                continue
            used.add(image)
            self.maps.append(dict(map=entry["map"], image=image, pointer=pointer))
        for image in sorted(used):
            self.audit.reference(layout_path, "/icons/" + image, f"{directory}/{image}.OZT")

    def run(self):
        self.fonts_and_package()
        self.look_documents()
        self.ornaments()
        return dict(
            status="static-startup-assets-audit-only", candidate=str(self.audit.root), source_root=str(self.source_root),
            summary=dict(runtime_font_faces=len(self.fonts),
                         missing_runtime_font_faces=[row["path"] for row in self.fonts if row["status"] not in ("exact", "case_difference")],
                         tracked_font_package_files=len(self.packaging),
                         missing_font_package_files=[row["path"] for row in self.packaging if row["candidate_status"] not in ("exact", "case_difference")],
                         valid_map_icon_mappings=len(self.maps),
                         references=dict(collections.Counter(row["status"] for row in self.audit.references)),
                         issues=dict(collections.Counter(row["code"] for row in self.audit.issues))),
            fonts=self.fonts, font_package=self.packaging, maps=self.maps, documents=self.documents,
            references=self.audit.references, issues=self.audit.issues,
            source_contract=[dict(path=path, sha256=sha256(self.source_root / path)) for path in SOURCE_CONTRACT],
            limitations=["File-reference and JSON-shape checks only; no font engine, image decoder, renderer or game is started.",
                         "Font faces and license/notice packaging files are counted separately; 25 package files do not mean 25 fonts.",
                         "Look value semantics, glyph coverage, theme-local optional fonts and runtime bitmap-bound overlays remain unverified.",
                         "Map icon mappings retain the client's WorldActive numbers; they are not inferred server map IDs."])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--source", type=Path, default=SOURCE_ROOT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    candidate, output = args.candidate.resolve(), args.output.resolve()
    if not candidate.is_dir() or output == candidate or candidate in output.parents:
        parser.error("candidate must exist and output must be outside candidate")
    report = ReadinessAudit(candidate, args.source.resolve()).run()
    report["candidate_manifest_sha256"] = sha256(candidate / "asset-manifest.json") if (candidate / "asset-manifest.json").is_file() else None
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
