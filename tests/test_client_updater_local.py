"""Local-feed acceptance using the same separately built updater as HTTP tests."""
import hashlib
import json
import os
from pathlib import Path
import unittest

from test_client_updater import UpdaterCase


class LocalSourceTests(UpdaterCase):
    def local_feed(self, version="v1", payload=b"first release\n", manifest=None):
        manifest = manifest or self.feed.manifest(version, payload)
        path = Path(self.temporary.name) / (version + " 离线源")
        (path / "objects").mkdir(parents=True)
        for row in manifest["files"]:
            (path / "objects" / row["sha256"]).write_bytes(self.feed.responses["/objects/" + row["sha256"]])
        raw = json.dumps(manifest, ensure_ascii=False).encode()
        (path / "manifest.json").write_bytes(raw)
        return path, hashlib.sha256(raw).hexdigest()

    def test_offline_install_upgrade_and_rollback_without_http(self):
        self.root = Path(self.temporary.name) / "玩家 安装目录"
        first, digest = self.local_feed()
        source_before = {p.relative_to(first): p.read_bytes() for p in first.rglob("*") if p.is_file()}
        self.cli("install-local", self.root, first, digest)
        self.cli("verify", self.root)
        before = self.state_bytes()
        self.cli("install-local", self.root, first, digest)
        self.assertEqual(self.state_bytes(), before)
        second, digest2 = self.local_feed("v2", b"second version")
        self.cli("install-local", self.root, second, digest2)
        self.assertEqual((self.release() / "Main").read_bytes(), b"second version")
        self.cli("rollback", self.root)
        self.assertEqual((self.release() / "Main").read_bytes(), b"first release\n")
        self.assertEqual({p.relative_to(first): p.read_bytes() for p in first.rglob("*") if p.is_file()}, source_before)
        self.assertEqual(self.feed.requests, [])

    def test_missing_corrupt_short_and_oversized_objects_keep_selector(self):
        self.install()
        before = self.state_bytes()
        for index, data in enumerate((None, b"wrong contents", b"x", b"too long" * 100)):
            with self.subTest(kind=index):
                path, digest = self.local_feed("bad" + str(index), b"wanted payload")
                obj = next((path / "objects").iterdir())
                if data is None:
                    obj.unlink()
                else:
                    obj.write_bytes(data)
                self.cli("install-local", self.root, path, digest, success=False)
                self.assertEqual(self.state_bytes(), before)
        self.cli("verify", self.root)

    def test_wrong_manifest_digest_keeps_selector(self):
        self.install()
        before = self.state_bytes()
        path, _ = self.local_feed("v2")
        self.cli("install-local", self.root, path, "0" * 64, success=False)
        self.assertEqual(self.state_bytes(), before)

    def test_local_manifest_uses_same_platform_and_path_validation(self):
        self.install()
        before = self.state_bytes()
        for index, edit in enumerate((lambda m: m.update(platform="other-platform"),
                                     lambda m: m["files"][0].update(path="../outside"))):
            manifest = self.feed.manifest("unsafe" + str(index))
            edit(manifest)
            path, digest = self.local_feed("unsafe" + str(index), manifest=manifest)
            self.cli("install-local", self.root, path, digest, success=False)
            self.assertEqual(self.state_bytes(), before)

    def test_overlap_is_rejected_before_writing_input(self):
        path, digest = self.local_feed()
        before = {p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}
        for root in (path, path / "nested install", path.parent):
            with self.subTest(root=root.name):
                self.cli("install-local", root, path, digest, success=False)
        self.assertEqual({p.relative_to(path): p.read_bytes() for p in path.rglob("*") if p.is_file()}, before)
        self.assertFalse((path.parent / ".update.lock").exists())

    def test_missing_source_and_invalid_digest_do_not_create_installation(self):
        self.cli("install-local", self.root, Path(self.temporary.name) / "missing", "0" * 64, success=False)
        self.assertFalse(self.root.exists())
        path, _ = self.local_feed()
        self.cli("install-local", self.root, path, "invalid", success=False)
        self.assertFalse(self.root.exists())

    def test_oversized_manifest_is_bounded(self):
        self.install()
        before = self.state_bytes()
        path, _ = self.local_feed()
        raw = b" " * (16 * 1024 * 1024 + 1)
        (path / "manifest.json").write_bytes(raw)
        self.cli("install-local", self.root, path, hashlib.sha256(raw).hexdigest(), success=False)
        self.assertEqual(self.state_bytes(), before)

    @unittest.skipIf(os.name == "nt", "Symlinks need native Windows acceptance")
    def test_links_in_source_manifest_objects_and_ancestors_are_rejected(self):
        path, digest = self.local_feed()
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        alias = outside / "alias"
        alias.symlink_to(path, target_is_directory=True)
        self.cli("install-local", self.root, alias, digest, success=False)
        self.cli("install-local", self.root, alias / ".." / "alias", digest, success=False)
        for relative in ("manifest.json", "objects/" + next((path / "objects").iterdir()).name):
            target = path / relative
            saved = outside / target.name
            target.rename(saved)
            target.symlink_to(saved)
            self.cli("install-local", self.root, path, digest, success=False)
            target.unlink()
            saved.rename(target)
        self.assertFalse((self.root / "current.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
