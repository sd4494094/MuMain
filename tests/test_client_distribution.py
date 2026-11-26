"""Self-contained Linux bundle acceptance; publish the updater before running."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ClientUpdater"))
spec = importlib.util.spec_from_file_location("client_package", ROOT / "tools/ClientUpdater/package.py")
packager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packager)
PUBLISH = Path(os.environ.get("CLIENT_UPDATER_PUBLISH", ROOT / "out/updater-distribution/publish"))
NOTICES = Path(os.environ.get("CLIENT_UPDATER_RUNTIME_NOTICES", "missing-runtime-notices"))


@unittest.skipUnless(sys.platform.startswith("linux"), "This bundle targets Linux x64")
class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((PUBLISH / "ClientUpdater").is_file(), "Publish a self-contained updater first")
        self.temp = tempfile.TemporaryDirectory(prefix="mumain-distribution-")
        self.base = Path(self.temp.name)
        self.output = self.base / "发行 包"
        self.install = self.base / "玩家 安装"
        self.source = self.base / "source"
        (self.source / "Data").mkdir(parents=True)
        (self.source / "Main").write_text('#!/bin/sh\nprintf "%s\\n" "$@" > arguments.txt\nexit 37\n')
        (self.source / "Main").chmod(0o755)
        (self.source / "config.ini.template").write_text("default preferences\n")
        (self.source / "Data/Macro.txt").write_text("default macro\n")
        self.feed = self.base / "feed"
        from publish import publish
        self.digest = publish(self.source, self.feed, "v1", "linux-x64", "Main")["manifest_sha256"]
        self.bin = self.base / "minimal-bin"
        self.bin.mkdir()
        shutil.copy2(shutil.which("dirname"), self.bin / "dirname")
        self.environment = os.environ.copy()
        self.environment.update(PATH=str(self.bin), DOTNET_ROOT=str(self.base / "no-sdk"),
                                DOTNET_ROOT_X64=str(self.base / "no-sdk"), DOTNET_MULTILEVEL_LOOKUP="0")

    def tearDown(self):
        self.temp.cleanup()

    def package(self, output=None, feed=None, digest=None, updater=None):
        return packager.package(updater or PUBLISH, feed or self.feed, output or self.output,
                                digest or self.digest, NOTICES)

    def run_bundle(self, command, *args, expected=0, bundle=None):
        process = subprocess.run([str((bundle or self.output) / command), *map(str, args)],
                                 cwd=self.base, env=self.environment, text=True, capture_output=True, timeout=30)
        self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
        return process

    def runtime(self):
        return self.install / "runs" / json.loads((self.install / "runtime.json").read_text())["directory"]

    def test_bundle_install_launch_update_rollback_without_installed_dotnet_or_python(self):
        self.package()
        self.assertIsNone(shutil.which("dotnet", path=self.environment["PATH"]))
        self.assertIsNone(shutil.which("python3", path=self.environment["PATH"]))
        self.run_bundle("install.sh", self.install)
        self.run_bundle("updater/ClientUpdater", "verify", self.install)
        literal = ["中文 参数", "literal;$(no-shell)"]
        self.run_bundle("launch.sh", self.install, *literal, expected=37)
        first = self.runtime()
        self.assertEqual((first / "arguments.txt").read_text().splitlines(), literal)
        (first / "config.ini").write_text("玩家偏好 v1\n")
        (first / "Data/Macro.txt").write_text("玩家宏 v1\n")
        (self.source / "version.txt").write_text("v2")
        from publish import publish
        second_feed = self.base / "feed-v2"
        second_digest = publish(self.source, second_feed, "v2", "linux-x64", "Main")["manifest_sha256"]
        second_bundle = self.base / "第二版 发行"
        self.package(second_bundle, second_feed, second_digest)
        self.run_bundle("install.sh", self.install, bundle=second_bundle)
        second = self.runtime()
        self.assertNotEqual(first, second)
        self.assertEqual((second / "config.ini").read_text(), "玩家偏好 v1\n")
        (second / "config.ini").write_text("玩家偏好 v2\n")
        self.run_bundle("updater/ClientUpdater", "rollback", self.install)
        self.run_bundle("updater/ClientUpdater", "prepare", self.install)
        self.assertNotEqual(self.runtime(), first)
        self.assertEqual((self.runtime() / "config.ini").read_text(), "玩家偏好 v2\n")
        self.assertEqual((self.runtime() / "Data/Macro.txt").read_text(), "玩家宏 v1\n")
        self.run_bundle("updater/ClientUpdater", "verify", self.install)
        for row in json.loads((self.output / "SHA256SUMS.json").read_text()):
            data = (self.output / row["path"]).read_bytes()
            self.assertEqual(len(data), row["bytes"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), row["sha256"])
        self.assertTrue((self.output / "licenses/dotnet/LICENSE.TXT").is_file())

    def test_packager_refuses_overwrite_overlap_and_linked_output(self):
        self.package()
        with self.assertRaises(FileExistsError):
            self.package()
        with self.assertRaises(ValueError):
            self.package(output=self.feed / "inside")
        alias = self.base / "alias"
        alias.symlink_to(self.feed, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.package(output=alias / "inside")

    def test_wrong_digest_missing_object_extra_file_and_source_link_are_rejected(self):
        with self.assertRaises(ValueError):
            self.package(digest="0" * 64)
        self.assertFalse(self.output.exists())
        obj = next((self.feed / "objects").iterdir())
        data = obj.read_bytes()
        obj.unlink()
        with self.assertRaises(ValueError):
            self.package()
        obj.write_bytes(data)
        extra = self.feed / "not-a-release-file"
        extra.write_text("do not distribute")
        with self.assertRaises(ValueError):
            self.package()
        extra.unlink()
        original = self.base / "object-original"
        obj.rename(original)
        obj.symlink_to(original)
        with self.assertRaises(ValueError):
            self.package()
        self.assertFalse(self.output.exists())

    def test_framework_dependent_input_is_rejected(self):
        framework = self.base / "framework-dependent"
        framework.mkdir()
        for name in packager.UPDATER_FILES:
            shutil.copy2(PUBLISH / name, framework / name)
        (framework / "ClientUpdater.runtimeconfig.json").write_text(json.dumps({
            "runtimeOptions": {"framework": {"name": "Microsoft.NETCore.App", "version": "10.0.0"}}}))
        with self.assertRaises(ValueError):
            self.package(updater=framework)
        self.assertFalse(self.output.exists())

    def test_bundle_damage_preserves_selected_release(self):
        self.package()
        self.run_bundle("install.sh", self.install)
        before = (self.install / "current.json").read_bytes()
        (self.source / "version.txt").write_bytes(b"v2")
        from publish import publish
        feed = self.base / "feed-v2"
        digest = publish(self.source, feed, "v2", "linux-x64", "Main")["manifest_sha256"]
        bundle = self.base / "damaged v2 bundle"
        self.package(bundle, feed, digest)
        checksum = hashlib.sha256(b"v2").hexdigest()
        (bundle / "feed/objects" / checksum).write_bytes(b"xx")
        self.run_bundle("install.sh", self.install, bundle=bundle, expected=1)
        self.assertEqual((self.install / "current.json").read_bytes(), before)
        fresh = self.base / "fresh player"
        self.run_bundle("install.sh", fresh, bundle=bundle, expected=1)
        self.assertFalse((fresh / "current.json").exists())
        self.assertEqual((self.install / "current.json").read_bytes(), before)
        self.run_bundle("updater/ClientUpdater", "verify", self.install)


if __name__ == "__main__":
    unittest.main(verbosity=2)
