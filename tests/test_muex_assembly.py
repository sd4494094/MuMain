#!/usr/bin/env python3
"""Exercise asset provenance and failure boundaries without running a game."""

import importlib.util
import json
import subprocess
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


if __name__ == "__main__":
    unittest.main()
