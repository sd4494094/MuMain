#!/usr/bin/env python3
"""Check that sparse resource gaps stay visible in startup asset reports."""

import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/MuEx"))
from audit_readiness import ReadinessAudit, font_references, tracked_font_package


class ReadinessAuditTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.json("Data/Render/Look.json", formatVersion=1, default={})
        self.json("Data/Maps/LightMood.json", formatVersion=1, default={})
        self.json("Data/Interface/MapNameOrnament/Layout.json", icons={"sample": dict(x=0, y=0, width=1, height=1)})
        self.json("Data/Interface/MapNameOrnament/MapIcons.json", maps=[dict(map=9, icon="sample")])
        self.write("Data/Interface/MapNameOrnament/sample.OZT")
        self.write("Data/Interface/RmlUi/map_name.rml", b'<img src="/Data/Interface/MapNameOrnament/SwirlLeft.tga"/>')
        self.write("Data/Interface/MapNameOrnament/SwirlLeft.OZT")
        for path in tracked_font_package(ROOT):
            self.write(path)

    def write(self, relative, value=b"asset"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
        return path

    def json(self, relative, **value):
        return self.write(relative, json.dumps(value).encode())

    def audit(self):
        return ReadinessAudit(self.root, ROOT).run()

    def test_font_faces_use_native_and_rml_sources_not_directory_count(self):
        fonts = font_references(ROOT)
        self.assertIn("fonts/NotoSansTC-Bold.otf", fonts)
        self.assertIn("fonts/DejaVuSans-BoldOblique.ttf", fonts)
        self.assertIn("fonts/MuMapName-Italic.otf", fonts)
        result = self.audit()
        self.assertEqual(result["summary"]["runtime_font_faces"], len(fonts))
        self.assertGreater(result["summary"]["tracked_font_package_files"], len(fonts))
        self.assertEqual(result["issues"], [])

    def test_missing_font_face_is_not_satisfied_by_developer_system_font(self):
        path = "fonts/NotoSansTC-Bold.otf"
        (self.root / path).unlink()
        result = self.audit()
        self.assertIn(path, result["summary"]["missing_runtime_font_faces"])
        self.assertIn(path, result["summary"]["missing_font_package_files"])

    def test_git_package_includes_notices_separately_from_runtime_faces(self):
        path = "fonts/MuMapName-NOTICE"
        (self.root / path).unlink()
        result = self.audit()
        self.assertNotIn(path, result["summary"]["missing_runtime_font_faces"])
        self.assertIn(path, result["summary"]["missing_font_package_files"])

    def test_map_icon_and_rml_swirl_follow_tga_to_ozt_contract(self):
        result = self.audit()
        images = [row["candidate_path"] for row in result["references"] if row.get("candidate_path", "").endswith(".OZT")]
        self.assertEqual(images, ["Data/Interface/MapNameOrnament/sample.OZT", "Data/Interface/MapNameOrnament/SwirlLeft.OZT"])
        self.assertEqual(result["maps"][0]["map"], 9)

    def test_bad_placement_is_ignored_with_warning_not_invented_image(self):
        self.json("Data/Interface/MapNameOrnament/Layout.json", icons={"sample": dict(x=0, y=0, width=0, height=1)})
        result = self.audit()
        self.assertEqual(result["summary"]["valid_map_icon_mappings"], 0)
        self.assertIn("ignored_ornament_mapping", result["summary"]["issues"])

    def test_render_json_is_parsed_and_absence_stays_explicit(self):
        self.write("Data/Render/Look.json", b"not JSON")
        self.assertIn("invalid_json", self.audit()["summary"]["issues"])
        (self.root / "Data/Render/Look.json").unlink()
        self.assertIn("resource_missing_loose", self.audit()["summary"]["issues"])

    def test_readiness_leaves_inputs_unchanged(self):
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.audit()
        after = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
