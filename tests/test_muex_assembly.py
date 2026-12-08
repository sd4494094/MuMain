#!/usr/bin/env python3
"""Exercise asset provenance and failure boundaries without running a game."""

import importlib.util
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/MuEx/assemble_candidate.py"
SPEC = importlib.util.spec_from_file_location("muex_assembly", MODULE_PATH)
ASSEMBLY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ASSEMBLY)


class MuExAssemblyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.muex, self.mumain = self.root / "muex", self.root / "mumain"
        self.output = self.root / "candidate"
        self.write(self.muex, "Data/Item/Sword.bmd", b"BMD\x0aasset")
        self.write(self.mumain, "Data/Items/Group00_Sword.json", b"{}")

    @staticmethod
    def write(root, relative, data):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def assemble(self, **kwargs):
        return ASSEMBLY.assemble(self.muex, self.mumain, self.output, **kwargs)

    def test_copies_independently_and_records_both_sources(self):
        self.write(self.mumain, "fonts/Example.ttf", b"font")
        report = self.assemble()
        manifest = json.loads((self.output / "asset-manifest.json").read_text())
        self.assertEqual(report["source_counts"], {"muex": 1, "mumain": 2})
        for row in manifest["files"]:
            output = self.output / row["path"]
            self.assertEqual(ASSEMBLY.digest(output), row["sha256"])
            self.assertNotEqual(output.stat().st_ino, Path(row["source_path"]).stat().st_ino)
        (self.output / "Data/Item/Sword.bmd").write_bytes(b"changed")
        self.assertEqual((self.muex / "Data/Item/Sword.bmd").read_bytes(), b"BMD\x0aasset")
        self.assertFalse((self.output / ".assembly-incomplete").exists())

    def test_different_overlap_requires_explicit_choice_before_writing(self):
        self.write(self.mumain, "Data/Item/Sword.bmd", b"BMD\x0anewer")
        with self.assertRaisesRegex(ValueError, "prefer-mumain"):
            self.assemble()
        self.assertFalse(self.output.exists())
        report = self.assemble(prefer_mumain=True)
        conflict = next(x for x in report["overlaps"] if not x["identical"])
        self.assertEqual(conflict["selected_source"], "mumain")
        self.assertNotEqual(conflict["muex"]["sha256"], conflict["mumain"]["sha256"])
        self.assertEqual((self.output / "Data/Item/Sword.bmd").read_bytes(), b"BMD\x0anewer")

    def test_normalizes_only_a_reviewed_jewel_model_selected_from_muex(self):
        original = b"BM\xc2\x09jewel-model-body"
        known_path = "Data/Item/CustomJewel01.bmd"
        different_path = "Data/Item/CustomJewel02.bmd"
        other_path = "Data/Item/CustomJewel03.bmd"
        source = self.write(self.muex, known_path, original)
        other = self.write(self.mumain, other_path, original)
        self.write(self.muex, different_path, original + b"unreviewed")
        reviewed_hash = hashlib.sha256(original).hexdigest()
        reviewed = {path.casefold(): reviewed_hash for path in (known_path, different_path, other_path)}
        with patch.object(ASSEMBLY, "REVIEWED_JEWEL_MODELS", reviewed):
            self.assemble()

        output = self.output / known_path
        self.assertEqual(output.read_bytes(), b"BMD\x0a" + original[4:])
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual((self.output / other_path).read_bytes(), other.read_bytes())
        self.assertEqual((self.output / different_path).read_bytes(), original + b"unreviewed")
        manifest = json.loads((self.output / "asset-manifest.json").read_text())
        row = next(entry for entry in manifest["files"] if entry["path"] == known_path)
        self.assertEqual(row["source_sha256"], reviewed_hash)
        self.assertEqual(row["sha256"], ASSEMBLY.digest(output))
        self.assertEqual(row["transformation"], "plain-bmd-header")

    def test_excludes_executables_in_data_and_root(self):
        self.write(self.muex, "Main.exe", b"MZgame")
        self.write(self.muex, "Data/evil.dll", b"not-a-library")
        self.write(self.muex, "Data/disguised.bmd", b"MZgame")
        report = self.assemble()
        self.assertFalse((self.output / "Main.exe").exists())
        self.assertFalse((self.output / "Data/evil.dll").exists())
        self.assertFalse((self.output / "Data/disguised.bmd").exists())
        self.assertEqual(len(report["excluded"]), 2)
        self.assertIn("Main.exe", report["source_root_entries_not_imported"]["muex"])

    def test_existing_output_is_never_overwritten(self):
        self.output.mkdir()
        sentinel = self.write(self.output, "keep.txt", b"keep")
        with self.assertRaisesRegex(ValueError, "must not exist"):
            self.assemble()
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_output_cannot_be_input_or_inside_input(self):
        for output in (self.muex, self.muex / "new", self.root):
            with self.subTest(output=output), self.assertRaises(ValueError):
                ASSEMBLY.assemble(self.muex, self.mumain, output)

    def test_symlinks_are_rejected_without_traversal(self):
        (self.muex / "Data/linked.bmd").symlink_to(self.muex / "Data/Item/Sword.bmd")
        with self.assertRaisesRegex(ValueError, "symlinks"):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_case_collisions_are_rejected_before_copy(self):
        self.write(self.muex, "Data/Item/sword.bmd", b"BMD\x0aother")
        with self.assertRaisesRegex(ValueError, "Case-insensitive"):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_explicit_symlink_skip_is_reported_without_following(self):
        (self.mumain / "Data/LinkedAssets").symlink_to(self.muex / "Data", target_is_directory=True)
        report = self.assemble(skip_symlinks=True)
        self.assertFalse((self.output / "Data/LinkedAssets").exists())
        self.assertEqual(report["excluded"][0]["reason"], "symlink-not-followed")

    def test_different_directory_casing_cannot_create_unportable_tree(self):
        self.write(self.mumain, "Data/item/Axe.bmd", b"BMD\x0aaxe")
        with self.assertRaisesRegex(ValueError, "case mismatch"):
            self.assemble()
        self.assertFalse(self.output.exists())

    def test_missing_assets_report_does_not_claim_readiness(self):
        report = self.assemble()
        self.assertIn("Data/Local/ServerList.json", report["missing_required_assets"])
        self.assertEqual(report["status"], "assembled-unverified-candidate")
        self.assertTrue(any("not decoded" in value for value in report["unresolved"]))

    def test_source_change_during_copy_leaves_incomplete_marker(self):
        original_copy = ASSEMBLY.copy_verified

        def change_before_copy(row, output):
            Path(row["source_path"]).write_bytes(b"changed-after-scan")
            original_copy(row, output)

        with patch.object(ASSEMBLY, "copy_verified", side_effect=change_before_copy):
            with self.assertRaisesRegex(ValueError, "Source changed"):
                self.assemble()
        self.assertTrue((self.output / ".assembly-incomplete").exists())
        self.assertFalse((self.output / "asset-manifest.json").exists())

    def test_baseline_tracking_uses_repository_relative_names(self):
        subprocess.run(["git", "init", "-q", str(self.mumain)], check=True)
        subprocess.run(["git", "-C", str(self.mumain), "add", "Data"], check=True)
        subprocess.run(["git", "-C", str(self.mumain), "-c", "user.name=Asset Test",
                        "-c", "user.email=assets@example.invalid", "-c", "commit.gpgsign=false",
                        "commit", "-qm", "test assets"], check=True)
        self.write(self.mumain, "fonts/Untracked.ttf", b"local-font")
        self.assemble()
        rows = json.loads((self.output / "asset-manifest.json").read_text())["files"]
        tracked = {r["path"]: r.get("git_tracked") for r in rows if r["source"] == "mumain"}
        self.assertTrue(tracked["Data/Items/Group00_Sword.json"])
        self.assertFalse(tracked["fonts/Untracked.ttf"])

    def test_explicit_supplement_records_provenance_and_excludes_code(self):
        extra = self.root / "extra"
        source = self.write(extra, "Data/NPC/Noah/Noah.bmd", b"BMD\x0acustom")
        self.write(extra, "Data/NPC/Noah/loader.dll", b"MZcode")
        report = self.assemble(supplements=[extra])
        self.assertEqual(report["inputs"]["supplements"], [str(extra)])
        self.assertEqual(report["source_counts"]["supplement:1"], 1)
        rows = json.loads((self.output / "asset-manifest.json").read_text())["files"]
        row = next(r for r in rows if r["source"] == "supplement:1")
        self.assertEqual(row["source_path"], str(source))
        target = self.output / row["path"]
        self.assertEqual(ASSEMBLY.digest(target), ASSEMBLY.digest(source))
        self.assertNotEqual(target.stat().st_ino, source.stat().st_ino)
        self.assertFalse((target.parent / "loader.dll").exists())

    def test_supplements_cannot_replace_even_identical_or_differently_cased_assets(self):
        extra = self.root / "extra"
        for data in (b"BMD\x0aasset", b"different"):
            self.write(extra, "Data/Item/sword.bmd", data)
            with self.assertRaisesRegex(ValueError, "must not replace"):
                self.assemble(supplements=[extra])
            self.assertFalse(self.output.exists())

    def test_supplements_cannot_collide_with_each_other(self):
        first, second = self.root / "first", self.root / "second"
        for root in (first, second):
            self.write(root, "Data/NPC/Noah.bmd", b"BMD\x0anpc")
        with self.assertRaisesRegex(ValueError, "must not replace"):
            self.assemble(supplements=[first, second])
        self.assertFalse(self.output.exists())

    def test_supplement_output_must_be_disjoint(self):
        extra = self.root / "extra"
        self.write(extra, "Data/NPC/Noah.bmd", b"BMD\x0anpc")
        with self.assertRaisesRegex(ValueError, "disjoint"):
            ASSEMBLY.assemble(self.muex, self.mumain, extra / "candidate", supplements=[extra])

    def test_empty_supplement_cannot_silently_supply_nothing(self):
        extra = self.root / "extra"
        extra.mkdir()
        with self.assertRaisesRegex(ValueError, "no importable assets"):
            self.assemble(supplements=[extra])
        self.assertFalse(self.output.exists())

    def item_presentation_input(self, number=2, texture_digest=None):
        definitions = {"formatVersion": 1, "group": 0, "items": [{"number": 1, "name": {"en": "Base"}}]}
        models = {"formatVersion": 1, "group": 0, "models": [{"number": 1, "file": "Data/Item/Existing.bmd"}]}
        self.write(self.mumain, "Data/Items/Group00_Sword.json", json.dumps(definitions).encode())
        self.write(self.mumain, "Data/Items/Models/Group00_Sword.json", json.dumps(models).encode())
        model = self.muex / "Data/Item/Sword.bmd"
        first = self.write(self.muex, "Data/Item/Texture/Sword.ozj", b"texture")
        second = self.write(self.muex, "Data/Effect/Flash.ozj", b"texture2")
        manifest = {"formatVersion": 1, "items": [{
            "group": 0, "number": number, "name": {"en": "Test sword"}, "width": 2, "height": 3,
            "model": {"file": "Data/Item/Sword.bmd", "sha256": ASSEMBLY.digest(model)},
            "textures": [
                {"file": "Data/Item/Texture/Sword.ozj", "sha256": texture_digest or ASSEMBLY.digest(first)},
                {"file": "Data/Effect/Flash.ozj", "sha256": ASSEMBLY.digest(second)},
            ],
            "inventory": {"anchor": [0.5, 0.6], "rotation": [270, -10, 0], "scale": 0.0025},
        }]}
        return self.write(self.root, "presentation.json", json.dumps(manifest).encode())

    def run_presentation_import(self, manifest_path):
        return subprocess.run([sys.executable, str(MODULE_PATH), "--muex", str(self.muex),
                               "--mumain-assets", str(self.mumain), "--output", str(self.output),
                               "--item-presentation", str(manifest_path)], capture_output=True, text=True)

    def test_reviewed_item_presentation_merges_both_catalogs_with_provenance(self):
        manifest_path = self.item_presentation_input()
        result = self.run_presentation_import(manifest_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        def read(path):
            return json.loads((self.output / path).read_text())

        definitions = read("Data/Items/Group00_Sword.json")
        models = read("Data/Items/Models/Group00_Sword.json")
        self.assertEqual(definitions["items"][0], {"number": 1, "name": {"en": "Base"}})
        self.assertEqual([row["number"] for row in definitions["items"]], [1, 2])
        self.assertEqual([row["number"] for row in models["models"]], [1, 2])
        self.assertEqual(models["models"][1]["textureFolders"], ["Item/Texture", "Effect"])
        report = read("assembly-report.json")["item_presentation"]
        self.assertEqual(report["items"], 1)
        self.assertEqual(report["source_sha256"], ASSEMBLY.digest(manifest_path))
        rows = read("asset-manifest.json")["files"]
        generated = [row for row in rows if row["source"] == "reviewed-item-presentation"]
        self.assertEqual(len(generated), 2)
        for row in generated:
            self.assertEqual(row["sha256"], ASSEMBLY.digest(self.output / row["path"]))
            self.assertEqual(row["base_sha256"], ASSEMBLY.digest(self.mumain / row["path"]))

    def test_reviewed_item_presentation_refuses_existing_item_or_wrong_texture(self):
        for kwargs, message in [
            ({"number": 1}, "Repeated item number"),
            ({"texture_digest": "0" * 64}, "Missing or different item presentation asset"),
        ]:
            with self.subTest(message=message):
                result = self.run_presentation_import(self.item_presentation_input(**kwargs))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse(self.output.exists())

    def test_reviewed_item_presentation_creates_extended_group_catalogs(self):
        manifest = self.item_presentation_input(number=511)
        contents = json.loads(manifest.read_text())
        contents["items"][0]["group"] = 31
        manifest.write_text(json.dumps(contents))
        result = self.run_presentation_import(manifest)
        self.assertEqual(result.returncode, 0, result.stderr)

        for path, section in (("Data/Items/Group31_Extended.json", "items"),
                              ("Data/Items/Models/Group31_Extended.json", "models")):
            catalog = json.loads((self.output / path).read_text())
            self.assertEqual(catalog["group"], 31)
            self.assertEqual([entry["number"] for entry in catalog[section]], [511])
            self.assertFalse((self.mumain / path).exists())
        report = json.loads((self.output / "assembly-report.json").read_text())
        self.assertEqual([row["base_sha256"] for row in report["item_presentation"]["catalogs"]], [None, None])

    def test_reviewed_item_presentation_configures_additional_equipment(self):
        path = self.item_presentation_input(number=20)
        manifest = json.loads(path.read_text())
        entry = manifest["items"][0]
        entry.update(group=18, slot="leftEarring", classRequirements={"darkKnight": 1, "summoner": 1})
        path.write_text(json.dumps(manifest))
        result = self.run_presentation_import(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        items = json.loads((self.output / "Data/Items/Group18_Extended.json").read_text())["items"]
        self.assertEqual(items[0]["slot"], entry["slot"])
        self.assertEqual(items[0]["classRequirements"], entry["classRequirements"])

    def test_reviewed_item_presentation_preserves_equipment_render_style(self):
        path = self.item_presentation_input(number=350)
        manifest = json.loads(path.read_text())
        manifest["items"][0].update(
            group=17, slot="flag", classRequirements={"darkKnight": 1}, renderStyle="skillParchment")
        path.write_text(json.dumps(manifest))
        result = self.run_presentation_import(path)
        self.assertEqual(result.returncode, 0, result.stderr)

        catalogs = self.output / "Data/Items"
        item, = json.loads((catalogs / "Group17_Extended.json").read_text())["items"]
        model, = json.loads((catalogs / "Models/Group17_Extended.json").read_text())["models"]
        self.assertEqual(item["slot"], "flag")
        self.assertNotIn("renderStyle", item)
        self.assertEqual(model["renderStyle"], "skillParchment")

    def test_reviewed_item_presentation_rejects_invalid_additional_equipment(self):
        for group, slot, classes in (
            (0, "mount", {"darkKnight": 1}),
            (17, "pet", {"darkKnight": 1}),
            (18, "rightEarring", {"darkKnight": False}),
            (17, "flag", {"unknownClass": 1}),
        ):
            with self.subTest(group=group, slot=slot, classes=classes):
                path = self.item_presentation_input()
                manifest = json.loads(path.read_text())
                manifest["items"][0].update(group=group, slot=slot, classRequirements=classes)
                path.write_text(json.dumps(manifest))
                result = self.run_presentation_import(path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Invalid additional equipment configuration", result.stderr)
                self.assertFalse(self.output.exists())

    def test_reviewed_item_presentation_preserves_hidden_inventory_model(self):
        manifest_path = self.item_presentation_input()
        manifest = json.loads(manifest_path.read_text())
        manifest["items"][0]["inventory"] = {"visible": False}
        manifest_path.write_text(json.dumps(manifest))
        result = self.run_presentation_import(manifest_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.output / "Data/Items/Models/Group00_Sword.json"
        models = json.loads(path.read_text())["models"]
        self.assertEqual(models[1]["inventory"], {"visible": False})
        self.assertEqual(models[1]["file"], "Data/Item/Sword.bmd")


if __name__ == "__main__":
    unittest.main()
