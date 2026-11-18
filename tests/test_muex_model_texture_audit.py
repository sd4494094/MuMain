#!/usr/bin/env python3
"""Test BMD observation reuse, texture lookup boundaries and runtime unknowns."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[1] / "tools/MuEx"
sys.path.insert(0, str(TOOLS))
from audit_candidate import CandidateAudit
from model_texture_audit import ModelTextureAudit


class ModelTextureAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "candidate"
        self.inventory = Path(temporary.name) / "inventory.jsonl"
        self.symbols = {"monster": {"MONSTER_MODEL_BULL_FIGHTER"}, "sound": set(),
                        "monster_sound": set(), "replacement": set()}
        self.limits = {"groups": 16, "numbers": 512, "map": 255, "stage": 255, "object": 159}
        for source, key in (("Models/ModelFiles", "models"), ("Monsters/Models", "models"),
                            ("Audio/SoundFiles", "sounds"), ("Monsters/Sounds", "soundSets"),
                            ("Maps/ObjectSounds", "objectSounds"), ("Items/Models/SharedModels", "models")):
            self.json("Data/" + source + ".json", **{key: []})
        self.file = "Data/Item/Model.bmd"
        self.write(self.file, b"test-model-bytes-no-decryption")
        self.json("Data/Items/Models/Group.json", group=0, models=[
            dict(number=3, file=self.file, textureFolders=["Item"])])
        self.observations = []
        self.observe(self.file, ["color.jpg"])

    def write(self, relative, content=b"texture"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def json(self, relative, **values):
        values.setdefault("formatVersion", 1)
        return self.write(relative, json.dumps(values).encode())

    def observe(self, relative, names):
        digest = hashlib.sha256((self.root / relative).read_bytes()).hexdigest()
        meshes = []
        for index, name in enumerate(names):
            raw = name.encode() if isinstance(name, str) else name
            raw = raw + bytes(max(0, 32 - len(raw)))
            meshes.append(dict(index=index, texture_index=index, texture_name=dict(raw_hex=raw.hex())))
        row = dict(path=relative, sha256=digest, source_hash_after=digest, status="success",
                   body=dict(status="success", issues={}, counts=dict(meshes=len(meshes)), meshes=meshes))
        self.observations.append(row)
        return row

    def audit(self):
        self.inventory.write_text("".join(json.dumps(row) + "\n" for row in self.observations))
        audit = CandidateAudit(self.root, self.symbols, self.limits)
        audit.run()
        return ModelTextureAudit(audit, self.inventory).run()

    def test_matching_body_and_jpg_to_ozj_with_case_correction(self):
        self.write("Data/Item/COLOR.OZJ")
        result = self.audit()
        self.assertEqual(result["models"][0]["status"], "body_matched")
        row = result["textures"][0]
        self.assertEqual(row["status"], "loose_reference_present")
        self.assertEqual(row["first_present_loose_path"], "Data/Item/COLOR.OZJ")
        self.assertTrue(row["path_case_difference"])

    def test_changed_candidate_does_not_reuse_original_inventory(self):
        self.write(self.file, b"baseline-overrode-original")
        result = self.audit()
        self.assertEqual(result["models"][0]["status"], "unknown_inventory_hash_mismatch")
        self.assertEqual(result["textures"], [])

    def test_rejects_changed_source_after_inventory_and_duplicate_path(self):
        self.observations[0]["source_hash_after"] = "changed"
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_inventory_hash_mismatch")
        self.observations.append(dict(self.observations[0]))
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_inventory_ambiguous")

    def test_inventory_basename_is_not_model_identity(self):
        self.observations[0]["path"] = "Data/Unrelated/Model.bmd"
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_no_inventory_body")

    def test_body_issues_or_incomplete_mesh_coverage_are_unknown(self):
        self.observations[0]["body"]["issues"] = {"bad_triangle": 1}
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_inventory_body_not_clean")
        self.observations[0]["body"]["issues"] = {}
        self.observations[0]["body"]["counts"]["meshes"] = 2
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_inventory_mesh_coverage")

    def test_missing_declared_texture_is_unknown_even_with_other_folder_match(self):
        self.write("Data/Other/color.OZJ")
        row = self.audit()["textures"][0]
        self.assertEqual(row["status"], "unknown_runtime_fallback_or_pack")
        self.assertEqual(row["possible_loaded_fallback_paths"], ["Data/Other/color.OZJ"])
        self.assertNotIn("selected_path", row)

    def test_no_fallback_file_still_does_not_prove_runtime_missing(self):
        row = self.audit()["textures"][0]
        self.assertEqual(row["status"], "unknown_runtime_fallback_or_pack")
        self.assertEqual(row["possible_loaded_fallback_paths"], [])

    def test_hidden_and_skin_hair_names_obey_loader_behavior(self):
        self.observations.clear()
        self.observe(self.file, ["hid", "skin_body.jpg", "hair01.tga", "Level5.jpg"])
        result = self.audit()["textures"]
        self.assertEqual(result[0]["status"], "hidden_texture")
        self.assertEqual(result[1]["status"], "unknown_runtime_fallback_or_pack")
        self.assertTrue(result[1]["marks_skin"])
        self.assertTrue(result[2]["marks_hair"])
        self.assertTrue(result[3]["marks_skin"])

    def test_texture_name_utf8_and_termination_are_not_guessed(self):
        self.observations.clear()
        self.observe(self.file, [b"\xff.jpg", b"a" * 32])
        result = self.audit()
        self.assertEqual(result["summary"]["texture_statuses"], {"unknown_texture_name": 2})

    def test_monster_override_and_map_folders_are_separate_branches(self):
        self.json("Data/Items/Models/Group.json", group=0, models=[])
        self.json("Data/Monsters/Models.json", formatVersion=2, models=[dict(
            slot="MONSTER_MODEL_BULL_FIGHTER", file=self.file, textureFolders=["Item"],
            textureNames={"00": "override.tga"},
            mapTextureFolders=[dict(maps=[{"map": 9, "stage": 2}], folders=["Alternate"])])])
        self.write("Data/Item/override.OZT")
        (self.root / "Data/Alternate").mkdir()
        rows = self.audit()["textures"]
        self.assertEqual(rows[0]["status"], "loose_reference_present")
        self.assertEqual(rows[0]["name_origin"], "json_override")
        self.assertEqual(rows[1]["status"], "unknown_runtime_fallback_or_pack")
        self.assertEqual(rows[1]["branch"]["maps"], [{"map": 9, "stage": 2}])

    def test_shared_items_retain_user_links_without_duplicate_loading_claim(self):
        self.json("Data/Items/Models/Group.json", group=2, models=[dict(number=3, model="shared"),
                                                                              dict(number=4, model="shared")])
        self.json("Data/Items/Models/SharedModels.json", models=[dict(name="shared", file=self.file,
                                                                     textureFolders=["Item"])])
        result = self.audit()
        self.assertEqual(len(result["models"]), 1)
        self.assertEqual(result["models"][0]["family"], "shared_item")
        self.assertEqual([row["number"] for row in result["models"][0]["users"]], [3, 4])

    def test_no_folders_and_unsupported_item_type_do_not_claim_missing(self):
        self.json("Data/Items/Models/Group.json", group=0, models=[dict(number=3, file=self.file)])
        self.assertEqual(self.audit()["textures"][0]["status"], "not_loaded_no_folders")
        self.observations.clear()
        self.observe(self.file, ["color.png"])
        self.json("Data/Items/Models/Group.json", group=0, models=[dict(number=3, file=self.file, textureFolders=["Item"])])
        self.assertEqual(self.audit()["textures"][0]["status"], "unsupported_item_texture_type")

    def test_audit_preserves_candidate_and_manifest(self):
        self.write("asset-manifest.json", b"original manifest bytes")
        before = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.audit()
        after = {path.relative_to(self.root): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)

    def test_invalid_definitions_are_unknown_instead_of_clean_join(self):
        self.json("Data/Items/Models/Group.json", group=99, models=[dict(number=3, file=self.file)])
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_definition_errors")
        self.json("Data/Items/Models/Group.json", group=0, models=[dict(number=3, file=self.file,
                                                                            textureFolders=None)])
        self.assertEqual(self.audit()["models"][0]["status"], "unknown_definition_errors")


if __name__ == "__main__":
    unittest.main()
