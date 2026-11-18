#!/usr/bin/env python3
"""Regression coverage for offline, source-contract-bound resource auditing."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


TOOL_PATH = Path(__file__).resolve().parents[1] / "tools/MuEx/audit_candidate.py"
SPEC = importlib.util.spec_from_file_location("muex_reference_audit", TOOL_PATH)
AUDIT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AUDIT)


class MuExReferenceAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.symbols = {"monster": {"MONSTER_MODEL_BULL_FIGHTER"}, "replacement": {"MODEL_BULL_FIGHTER"},
                        "sound": {"SOUND_WIND01"}, "monster_sound": {"SOUND_TRAP01"}}
        self.limits = {"groups": 16, "numbers": 512, "map": 255, "stage": 255, "object": 159}
        self.json("Data/Models/ModelFiles.json", models=[])
        self.json("Data/Monsters/Models.json", models=[], formatVersion=2)
        self.json("Data/Items/Models/SharedModels.json", models=[])
        self.json("Data/Audio/SoundFiles.json", sounds=[])
        self.json("Data/Monsters/Sounds.json", soundSets=[])
        self.json("Data/Maps/ObjectSounds.json", objectSounds=[])

    def write(self, path, value=b"asset"):
        output = self.root / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(value)
        return output

    def json(self, path, **values):
        values.setdefault("formatVersion", 1)
        return self.write(path, json.dumps(values).encode())

    def audit(self):
        return AUDIT.CandidateAudit(self.root, self.symbols, self.limits).run()

    def codes(self):
        return [issue["code"] for issue in self.audit()["issues"]]

    def test_actual_contract_tables_and_constants_can_be_read(self):
        symbols, limits, evidence = AUDIT.source_contract(TOOL_PATH.parents[2])
        self.assertIn("MONSTER_MODEL_BULL_FIGHTER", symbols["monster"])
        self.assertIn("MODEL_MERCHANT_FEMALE_HEAD+1", symbols["monster"])
        self.assertIn("SOUND_TRAP01", symbols["monster_sound"])
        self.assertEqual(limits["numbers"], 512)
        self.assertTrue(all(len(row["sha256"]) == 64 for row in evidence))

    def test_item_shared_reference_uses_shared_file_not_item_number(self):
        self.write("Data/Item/arbitrary.bmd")
        self.json("Data/Items/Models/SharedModels.json", models=[
            dict(name="shared", file="Data/Item/arbitrary.bmd", textureFolders=["Item"])])
        self.json("Data/Items/Models/arbitrary-name.json", group=2, models=[dict(number=511, model="shared")])
        result = self.audit()
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["summary"]["identities"]["item"], 1)
        self.assertTrue(any(row["requested"] == "Data/Item/arbitrary.bmd" for row in result["references"]))

    def test_duplicate_group_number_across_differently_named_files(self):
        for filename in ("first.json", "second.json"):
            self.json("Data/Items/Models/" + filename, group=2, models=[dict(number=3, file="Data/Item/a.bmd")])
        self.assertIn("duplicate_identity", self.codes())

    def test_same_file_with_different_item_ids_is_allowed(self):
        self.write("Data/Item/a.bmd")
        self.json("Data/Items/Models/group.json", group=2, models=[
            dict(number=3, file="Data/Item/a.bmd"), dict(number=4, file="Data/Item/a.bmd")])
        self.assertEqual(self.audit()["issues"], [])

    def test_case_difference_is_distinguished_from_missing(self):
        self.write("Data/Sound/Wind.WAV")
        self.json("Data/Audio/SoundFiles.json", sounds=[dict(id="SOUND_WIND01", file="Data/Sound/wind.wav")])
        result = self.audit()
        self.assertEqual(result["summary"]["references"]["case_difference"], 1)
        self.assertEqual(result["issues"], [])
        self.json("Data/Audio/SoundFiles.json", sounds=[dict(id="SOUND_WIND01", file="Data/Sound/missing.wav")])
        self.assertIn("resource_missing_loose", self.codes())

    def test_rejects_unsafe_path_and_symlink_without_reading_outside(self):
        outside = self.root.parent / (self.root.name + "-outside")
        outside.write_bytes(b"external")
        self.addCleanup(outside.unlink)
        (self.root / "linked").symlink_to(outside)
        audit = AUDIT.CandidateAudit(self.root, self.symbols, self.limits)
        first = audit.reference("test", "/file", "../outside")
        second = audit.reference("test", "/link", "linked")
        self.assertEqual(first["status"], "invalid_path")
        self.assertEqual(second["status"], "wrong_kind")
        self.assertEqual(outside.read_bytes(), b"external")

    def test_case_collision_is_ambiguous(self):
        self.write("Data/Item/A.bmd")
        self.write("Data/Item/a.bmd")
        audit = AUDIT.CandidateAudit(self.root, self.symbols, self.limits)
        reference = audit.reference("test", "/file", "Data/Item/A.bmd")
        self.assertEqual(reference["status"], "ambiguous_case")
        self.assertIn("case_collision", [issue["code"] for issue in audit.issues])

    def test_shared_model_undefined_duplicate_and_overrides(self):
        self.json("Data/Items/Models/SharedModels.json", models=[
            dict(name="same", file="Data/a.bmd"), dict(name="same", file="Data/b.bmd")])
        self.json("Data/Items/Models/group.json", group=0, models=[
            dict(number=0, model="absent", file="Data/c.bmd")])
        self.assertTrue({"duplicate_identity", "undefined_shared_model", "shared_model_override_forbidden"}
                        .issubset(set(self.codes())))

    def test_rejects_unknown_symbol_numeric_bounds_and_boolean_ids(self):
        self.json("Data/Audio/SoundFiles.json", sounds=[dict(id="SOUND_FAKE", file="Data/a.wav")])
        self.json("Data/Items/Models/group.json", group=0, models=[dict(number=True, file="Data/a.bmd")])
        codes = self.codes()
        self.assertIn("invalid_identity", codes)
        self.assertIn("invalid_item_number", codes)

    def test_monster_parts_texture_override_and_map_stage(self):
        self.write("Data/Monster/base.bmd")
        self.write("Data/Monster/variant.OZT")
        self.json("Data/Monsters/Models.json", formatVersion=2, models=[dict(
            slot="MONSTER_MODEL_BULL_FIGHTER", file="Data/Monster/base.bmd", textureFolders=["Monster"],
            textureNames={"0": "variant.tga"}, parts=[dict(file="Data/Monster/missing.bmd", textureFolders=["Monster"],
                                                         maps=[{"map": 9, "stage": 2}])])])
        result = self.audit()
        self.assertEqual(result["summary"]["references"]["missing_loose"], 1)
        self.assertEqual(result["map_references"][0]["value"], {"map": 9, "stage": 2})
        self.assertTrue(any(row.get("candidate_path") == "Data/Monster/variant.OZT" for row in result["references"]))

    def test_monster_sound_id_conflict_uses_case_insensitive_files(self):
        self.write("Data/Sound/a.wav")
        self.write("Data/Sound/b.wav")
        self.json("Data/Monsters/Sounds.json", soundSets=[
            dict(name="first", sounds=[dict(id="SOUND_TRAP01", file="Data/Sound/a.wav")]),
            dict(name="second", sounds=[dict(id="SOUND_TRAP01", file="Data/Sound/A.WAV")])])
        self.assertNotIn("conflicting_monster_sound_id", self.codes())
        self.json("Data/Monsters/Sounds.json", soundSets=[
            dict(name="first", sounds=[dict(id="SOUND_TRAP01", file="Data/Sound/a.wav")]),
            dict(name="second", sounds=[dict(id="SOUND_TRAP01", file="Data/Sound/b.wav")])])
        self.assertIn("conflicting_monster_sound_id", self.codes())

    def test_missing_map_file_has_no_invented_world_directory(self):
        self.json("Data/Maps/ObjectSounds.json", objectSounds=[
            dict(maps=[24, {"map": 9, "stage": 2}], sound=dict(file="Data/Sound/missing.wav"))])
        result = self.audit()
        self.assertEqual(result["summary"]["references"]["missing_loose"], 1)
        self.assertFalse(any("World" in str(row) for row in result["references"]))

    def test_malformed_json_and_nested_values_report_without_crashing(self):
        self.write("Data/Audio/SoundFiles.json", b"{")
        self.json("Data/Monsters/Models.json", models=[dict(
            slot="MONSTER_MODEL_BULL_FIGHTER", file="Data/a.bmd", textureFolders=None,
            parts=[3], mapTextureFolders=None, textureNames=[], bitmaps=[False])])
        codes = self.codes()
        self.assertIn("invalid_json", codes)
        self.assertIn("invalid_object_list", codes)
        self.assertIn("invalid_texture_names", codes)

    def test_audit_does_not_change_candidate(self):
        before = {path.relative_to(self.root): AUDIT.sha256(path) for path in self.root.rglob("*") if path.is_file()}
        self.audit()
        after = {path.relative_to(self.root): AUDIT.sha256(path) for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
