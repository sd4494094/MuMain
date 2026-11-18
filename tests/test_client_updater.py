"""HTTP/process integration tests for the separately built ClientUpdater CLI.

Build tools/ClientUpdater/ClientUpdater.csproj in Release before running this file.
All servers bind loopback and all installations live in temporary directories.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
DLL = Path(os.environ.get("CLIENT_UPDATER_DLL", ROOT / "tools/ClientUpdater/bin/Release/net10.0/ClientUpdater.dll"))
DOTNET = os.environ.get("DOTNET", "dotnet")
EXECUTABLE = os.environ.get("CLIENT_UPDATER_EXECUTABLE")
CLI = [EXECUTABLE] if EXECUTABLE else [DOTNET, str(DLL)]
FIXTURE = Path(os.environ.get("CLIENT_UPDATER_FIXTURE", ROOT / "out/updater-tests/fixture-bin"))
PLATFORM = {"Linux": "linux", "Windows": "win", "Darwin": "osx"}[platform.system()] + (
    "-arm64" if platform.machine().lower() in ("aarch64", "arm64") else "-x64")
spec = importlib.util.spec_from_file_location("updater_publish", ROOT / "tools/ClientUpdater/publish.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


class Feed:
    def __init__(self):
        self.responses = {}
        self.requests = []
        self.mode = "normal"
        self.entered = threading.Event()
        self.release = threading.Event()
        feed = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                feed.requests.append((self.path, self.headers.get("Range")))
                data = feed.responses.get(self.path)
                if data is None:
                    self.send_error(404)
                    return
                is_object = "/objects/" in self.path
                if is_object and feed.mode == "hold":
                    feed.entered.set()
                    if not feed.release.wait(20):
                        self.send_error(503)
                        return
                if is_object and feed.mode == "transient":
                    feed.mode = "normal"
                    self.send_error(503)
                    return
                if is_object and feed.mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/redirect-target")
                    self.end_headers()
                    return
                requested = self.headers.get("Range")
                offset = int(requested.removeprefix("bytes=").removesuffix("-")) if requested else 0
                use_range = is_object and requested and feed.mode != "ignore-range"
                if not use_range:
                    offset = 0
                self.send_response(206 if use_range else 200)
                if use_range:
                    start = offset + 1 if feed.mode == "bad-range" else offset
                    self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
                self.send_header("Content-Length", str(len(data) - offset))
                self.end_headers()
                body = data[offset:]
                if is_object and feed.mode == "corrupt":
                    body = bytes(b ^ 1 for b in body)
                if is_object and feed.mode == "interrupt":
                    body = body[:65536]
                try:
                    self.wfile.write(body)
                    self.wfile.flush()
                    if is_object and feed.mode == "interrupt":
                        self.connection.shutdown(socket.SHUT_RDWR)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/"

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def manifest(self, version="v1", payload=b"first release\n", files=None):
        digest = hashlib.sha256(payload).hexdigest()
        manifest = {"format": 1, "version": version, "platform": PLATFORM, "entryPoint": "Main",
                    "files": files if files is not None else [
                        {"path": "Main", "bytes": len(payload), "sha256": digest, "executable": True}]}
        self.responses["/objects/" + digest] = payload
        return manifest

    def expose(self, manifest):
        raw = json.dumps(manifest, ensure_ascii=False).encode()
        return self.expose_raw(raw)

    def expose_raw(self, raw):
        self.responses["/manifest.json"] = raw
        return self.base + "manifest.json", hashlib.sha256(raw).hexdigest()


class UpdaterCase(unittest.TestCase):
    def setUp(self):
        self.assertTrue(Path(EXECUTABLE).is_file() if EXECUTABLE else DLL.exists(), "Build ClientUpdater in Release first")
        self.temporary = tempfile.TemporaryDirectory(prefix="mumain-updater-test-")
        self.root = Path(self.temporary.name) / "install"
        self.feed = Feed()

    def tearDown(self):
        self.feed.close()
        self.temporary.cleanup()

    def cli(self, *args, success=True):
        result = subprocess.run([*CLI, *map(str, args)], text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        return result

    def install(self, manifest=None, success=True):
        url, digest = self.feed.expose(manifest or self.feed.manifest())
        return self.cli("install", self.root, url, digest, success=success)

    def state_bytes(self):
        return (self.root / "current.json").read_bytes()

    def release(self, which="current"):
        state = json.loads(self.state_bytes())[which]
        return self.root / "releases" / (state["version"] + "-" + state["manifestSha256"])

    def partial(self, manifest, data):
        path = self.root / "downloads" / (manifest["files"][0]["sha256"] + ".part")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


class UpdaterTests(UpdaterCase):
    def test_clean_install_upgrade_verify_and_rollback(self):
        first = self.feed.manifest()
        self.install(first)
        self.cli("verify", self.root)
        old = self.release()
        self.assertEqual((old / "Main").read_bytes(), b"first release\n")
        self.install(self.feed.manifest("v2", b"second release"))
        current = self.release()
        self.assertNotEqual(current, old)
        self.assertEqual(self.release("previous"), old)
        self.cli("rollback", self.root)
        self.assertEqual(self.release(), old)
        self.assertEqual((current / "Main").read_bytes(), b"second release")
        self.cli("verify", self.root)

    def test_idempotent_install_reuses_payload(self):
        manifest = self.feed.manifest()
        self.install(manifest)
        state = self.state_bytes()
        self.feed.requests.clear()
        self.install(manifest)
        self.assertEqual(self.state_bytes(), state)
        self.assertFalse(any("/objects/" in p for p, _ in self.feed.requests))

    def test_interrupted_download_survives_new_process(self):
        self.install()
        before = self.state_bytes()
        payload = bytes(range(256)) * 8192
        manifest = self.feed.manifest("v2", payload)
        self.feed.mode = "interrupt"
        self.install(manifest, success=False)
        self.assertEqual(self.state_bytes(), before)
        partial = self.root / "downloads" / (manifest["files"][0]["sha256"] + ".part")
        offset = partial.stat().st_size
        self.assertGreater(offset, 0)
        self.assertLess(offset, len(payload))
        self.feed.mode = "normal"
        self.feed.requests.clear()
        self.install(manifest)
        self.assertIn(("/objects/" + manifest["files"][0]["sha256"], f"bytes={offset}-"), self.feed.requests)
        self.assertEqual((self.release() / "Main").read_bytes(), payload)

    def test_server_ignoring_range_restarts_instead_of_appending(self):
        manifest = self.feed.manifest(payload=b"whole payload")
        self.partial(manifest, b"whole")
        self.feed.mode = "ignore-range"
        self.install(manifest)
        self.assertEqual((self.release() / "Main").read_bytes(), b"whole payload")

    def test_bad_content_range_is_rejected(self):
        manifest = self.feed.manifest(payload=b"whole payload")
        self.partial(manifest, b"whole")
        self.feed.mode = "bad-range"
        self.install(manifest, success=False)
        self.assertFalse((self.root / "current.json").exists())

    def test_transient_failure_is_retried(self):
        self.feed.mode = "transient"
        self.install()
        self.assertEqual(sum("/objects/" in p for p, _ in self.feed.requests), 2)

    def test_checksum_failure_preserves_current(self):
        self.install()
        before = self.state_bytes()
        manifest = self.feed.manifest("v2", b"another version")
        self.feed.mode = "corrupt"
        self.install(manifest, success=False)
        self.assertEqual(self.state_bytes(), before)
        self.cli("verify", self.root)

    def test_manifest_pin_checked_before_payload_requests(self):
        url, _ = self.feed.expose(self.feed.manifest())
        self.cli("install", self.root, url, "0" * 64, success=False)
        self.assertEqual(self.feed.requests, [("/manifest.json", None)])

    def test_missing_payload_preserves_current(self):
        self.install()
        before = self.state_bytes()
        manifest = self.feed.manifest("v2", b"missing")
        del self.feed.responses["/objects/" + manifest["files"][0]["sha256"]]
        self.install(manifest, success=False)
        self.assertEqual(self.state_bytes(), before)

    def test_redirect_is_not_followed(self):
        self.feed.mode = "redirect"
        self.install(success=False)
        self.assertFalse(any(p == "/redirect-target" for p, _ in self.feed.requests))

    def test_unsafe_paths_are_rejected_before_payload(self):
        for name in ("../outside", "/absolute", "C:/escape", "Data\\evil", "aux.txt", "Data/a:stream", "Data/a.", ".release.json", ".release.json/a"):
            with self.subTest(name=name):
                manifest = self.feed.manifest()
                manifest["files"][0]["path"] = name
                manifest["entryPoint"] = name
                self.feed.requests.clear()
                self.install(manifest, success=False)
                self.assertEqual(self.feed.requests, [("/manifest.json", None)])

    def test_duplicate_case_and_parent_path_conflicts(self):
        for names in (("Main", "main"), ("Main", "Main/child"), ("Data/Main", "data/other")):
            with self.subTest(names=names):
                manifest = self.feed.manifest()
                row = manifest["files"][0]
                manifest["files"] = [dict(row, path=name) for name in names]
                manifest["entryPoint"] = names[0]
                self.install(manifest, success=False)

    def test_wrong_platform_unknown_fields_and_null_file(self):
        base = self.feed.manifest()
        wrong_platform = dict(base, platform="unsupported-x64")
        unknown = dict(base, unexpected=True)
        missing = dict(base)
        del missing["entryPoint"]
        for manifest in (wrong_platform, unknown, missing, dict(base, files=[None])):
            with self.subTest(manifest=manifest):
                self.install(manifest, success=False)

    def test_duplicate_json_properties_rejected(self):
        raw = json.dumps(self.feed.manifest()).encode().replace(b'"format": 1', b'"format": 1, "format": 1')
        url, digest = self.feed.expose_raw(raw)
        self.cli("install", self.root, url, digest, success=False)

    def test_non_loopback_cleartext_and_embedded_credentials_rejected(self):
        for uri in ("http://192.0.2.1/manifest", "https://user:secret@example.invalid/manifest", "https://example.invalid/manifest?token=x"):
            with self.subTest(uri=uri.split(":")[0]):
                result = self.cli("install", self.root, uri, "0" * 64, success=False)
                self.assertNotIn("secret", result.stderr)
                self.assertFalse(self.root.exists())

    def test_selector_write_failure_keeps_previous_version_and_is_retryable(self):
        self.install()
        before = self.state_bytes()
        blocked = self.root / ".current.tmp"
        blocked.mkdir()
        manifest = self.feed.manifest("v2", b"next payload")
        self.install(manifest, success=False)
        self.assertEqual(self.state_bytes(), before)
        blocked.rmdir()
        self.feed.requests.clear()
        self.install(manifest)
        self.assertFalse(any("/objects/" in p for p, _ in self.feed.requests))
        self.cli("verify", self.root)

    def test_corrupt_previous_version_cannot_be_activated(self):
        self.install()
        old = self.release()
        self.install(self.feed.manifest("v2", b"next"))
        before = self.state_bytes()
        (old / "Main").write_bytes(b"tampered")
        self.cli("rollback", self.root, success=False)
        self.assertEqual(self.state_bytes(), before)

    def test_corrupt_current_and_extra_files_are_detected(self):
        self.install()
        release = self.release()
        extra = release / "extra"
        extra.write_text("unexpected")
        self.cli("verify", self.root, success=False)
        extra.unlink()
        (release / "Main").write_bytes(b"tampered")
        self.cli("verify", self.root, success=False)

    @unittest.skipIf(os.name == "nt", "Creating symlinks may require Windows developer mode")
    def test_symlinked_root_cache_and_release_are_rejected(self):
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        self.root.symlink_to(outside, target_is_directory=True)
        self.install(success=False)
        self.assertEqual(list(outside.iterdir()), [])
        self.root.unlink()
        self.root.mkdir()
        (self.root / "downloads").symlink_to(outside, target_is_directory=True)
        self.install(success=False)
        self.assertEqual(list(outside.iterdir()), [])
        (self.root / "downloads").unlink()
        self.install()
        main = self.release() / "Main"
        main.unlink()
        target = outside / "secret"
        target.write_bytes(b"first release\n")
        main.symlink_to(target)
        self.cli("verify", self.root, success=False)
        self.assertEqual(target.read_bytes(), b"first release\n")

    def test_concurrent_updater_is_rejected(self):
        url, digest = self.feed.expose(self.feed.manifest())
        self.feed.mode = "hold"
        process = subprocess.Popen([*CLI, "install", str(self.root), url, digest], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertTrue(self.feed.entered.wait(10))
            self.cli("install", self.root, url, digest, success=False)
        finally:
            self.feed.release.set()
            stdout, stderr = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.cli("verify", self.root)

    def test_publish_tool_feed_installs_and_preserves_source(self):
        source = Path(self.temporary.name) / "source"
        (source / "Data").mkdir(parents=True)
        (source / "Main").write_bytes(b"program")
        (source / "Data/中文.json").write_text('{"text":"中文"}', encoding="utf-8")
        output = Path(self.temporary.name) / "feed"
        result = publisher.publish(source, output, "published", PLATFORM, "Main")
        self.assertEqual(result["files"], 2)
        for path in output.rglob("*"):
            if path.is_file():
                self.feed.responses["/" + path.relative_to(output).as_posix()] = path.read_bytes()
        self.cli("install", self.root, self.feed.base + "manifest.json", result["manifest_sha256"])
        self.cli("verify", self.root)
        self.assertEqual((self.release() / "Data/中文.json").read_bytes(), (source / "Data/中文.json").read_bytes())
        with self.assertRaises(FileExistsError):
            publisher.publish(source, output, "published", PLATFORM, "Main")


class LauncherTests(UpdaterCase):
    def fixture_manifest(self, version="v1", invalid_executable=False):
        entry = "ClientLaunchFixture.exe" if os.name == "nt" else "ClientLaunchFixture"
        self.assertTrue((FIXTURE / entry).is_file(), "Build the launch fixture first")
        contents = {path.name: path.read_bytes() for path in FIXTURE.iterdir()
                    if path.is_file() and path.suffix != ".pdb"}
        if invalid_executable:
            contents[entry] = b"not an executable"
        contents.update({"version.txt": version.encode(), "config.ini.template": b"default preferences\n",
                         "Data/Macro.txt": b"default macro\n"})
        rows = []
        for name, data in contents.items():
            digest = hashlib.sha256(data).hexdigest()
            self.feed.responses["/objects/" + digest] = data
            rows.append({"path": name, "sha256": digest, "bytes": len(data), "executable": name == entry})
        return {"format": 1, "version": version, "platform": PLATFORM, "entryPoint": entry, "files": rows}

    def runtime(self):
        state = json.loads((self.root / "runtime.json").read_text())
        return self.root / "runs" / state["directory"]

    def launch(self, *args, expected=0):
        result = subprocess.run(self.launch_command(*args), env=self.launch_environment(), text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def launch_command(self, *args):
        return [*CLI, "launch", str(self.root), "--", *args]

    def launch_environment(self):
        env = os.environ.copy()
        env["DOTNET_ROOT"] = str(Path(shutil.which(DOTNET)).resolve().parent)
        env.update(MU_DATA_OVERLAY="untrusted-overlay", MU_CONTROL_SOCKET="untrusted-control")
        return env

    def wait_for(self, predicate):
        deadline = time.monotonic() + 10
        while not predicate():
            if time.monotonic() > deadline:
                self.fail("Timed out waiting for a fixture signal")
            threading.Event().wait(.01)

    def test_prepare_seeds_and_reuses_private_runtime(self):
        self.install(self.fixture_manifest())
        self.cli("prepare", self.root)
        runtime = self.runtime()
        self.assertEqual((runtime / "config.ini").read_bytes(), b"default preferences\n")
        self.assertFalse((self.release() / "config.ini").exists())
        self.cli("prepare", self.root)
        self.assertEqual(self.runtime(), runtime)
        if os.name != "nt":
            self.assertEqual(runtime.stat().st_mode & 0o777, 0o700)
            self.assertEqual((runtime / "config.ini").stat().st_mode & 0o777, 0o600)

    def test_launch_uses_selected_copy_and_literal_arguments(self):
        self.install(self.fixture_manifest())
        args = ["record", "中文 with spaces", "literal;$(no-shell)", "/u127.0.0.1"]
        self.launch(*args)
        runtime = self.runtime()
        observed = json.loads((runtime / "observations.json").read_text())
        self.assertEqual(Path(observed["cwd"]), runtime)
        self.assertEqual(Path(observed["executable"]).parent, runtime)
        self.assertEqual(observed["arguments"], args)
        self.assertIsNone(observed["overlay"])
        self.assertIsNone(observed["control"])
        self.assertFalse((self.root / "session.json").exists())
        self.cli("verify", self.root)

    def test_update_and_rollback_keep_latest_game_saved_preferences(self):
        self.install(self.fixture_manifest())
        self.launch("write", "中文偏好 v1\n", "玩家宏一\n")
        first = self.runtime()
        self.install(self.fixture_manifest("v2"))
        self.launch("record")
        second = self.runtime()
        self.assertNotEqual(first, second)
        self.assertEqual((second / "config.ini").read_text(), "中文偏好 v1\n")
        self.assertEqual((second / "Data/Macro.txt").read_text(), "玩家宏一\n")
        self.launch("write", "changed in v2\n", "宏二\n")
        self.cli("rollback", self.root)
        self.launch("record")
        third = self.runtime()
        self.assertNotIn(third, (first, second))
        self.assertEqual((third / "version.txt").read_text(), "v1")
        self.assertEqual((third / "config.ini").read_text(), "changed in v2\n")
        self.assertEqual((third / "Data/Macro.txt").read_text(), "宏二\n")
        self.assertTrue((first / "observations.json").exists())
        self.cli("verify", self.root)

    def test_child_exit_code_is_returned_and_session_cleared(self):
        self.install(self.fixture_manifest())
        self.launch("exit", "37", expected=37)
        self.assertFalse((self.root / "session.json").exists())
        self.cli("verify", self.root)

    def test_failed_start_clears_session_and_preserves_package(self):
        self.install(self.fixture_manifest(invalid_executable=True))
        self.launch("record", expected=1)
        self.assertFalse((self.root / "session.json").exists())
        self.cli("verify", self.root)

    def test_runtime_tampering_stops_launch(self):
        self.install(self.fixture_manifest())
        self.cli("prepare", self.root)
        (self.runtime() / "version.txt").write_text("tampered")
        self.launch("record", expected=1)
        self.assertFalse((self.runtime() / "observations.json").exists())
        self.cli("verify", self.root)

    def test_runtime_selector_failure_preserves_user_files_and_is_retryable(self):
        self.install(self.fixture_manifest())
        self.launch("write", "keep these preferences", "keep this macro")
        previous = (self.root / "runtime.json").read_bytes()
        self.install(self.fixture_manifest("v2"))
        blocker = self.root / ".runtime.tmp"
        blocker.mkdir()
        self.cli("prepare", self.root, success=False)
        self.assertEqual((self.root / "runtime.json").read_bytes(), previous)
        self.assertEqual((self.runtime() / "config.ini").read_text(), "keep these preferences")
        blocker.rmdir()
        self.launch("record")
        self.assertEqual((self.runtime() / "config.ini").read_text(), "keep these preferences")

    def test_missing_previous_run_does_not_silently_discard_settings(self):
        self.install(self.fixture_manifest())
        self.launch("record")
        shutil.rmtree(self.runtime())
        previous = (self.root / "runtime.json").read_bytes()
        self.install(self.fixture_manifest("v2"))
        self.cli("prepare", self.root, success=False)
        self.assertEqual((self.root / "runtime.json").read_bytes(), previous)

    def test_update_and_second_launch_rejected_while_child_runs(self):
        self.install(self.fixture_manifest())
        self.cli("prepare", self.root)
        runtime = self.runtime()
        process = subprocess.Popen(self.launch_command("hold"), env=self.launch_environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.wait_for(lambda: (runtime / "ready").exists())
            before = self.state_bytes()
            self.install(self.fixture_manifest("v2"), success=False)
            self.launch("record", expected=1)
            self.assertEqual(self.state_bytes(), before)
        finally:
            (runtime / "stop").touch()
            stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, stdout + stderr)
        self.cli("verify", self.root)

    def test_unknown_pending_launch_is_retained_for_recovery(self):
        self.install(self.fixture_manifest())
        lease = self.root / "session.json"
        lease.write_text(json.dumps({"launcher": {"pid": 1, "startToken": "unknown"}, "child": None}))
        before = lease.read_bytes()
        self.cli("status", self.root, success=False)
        self.assertEqual(lease.read_bytes(), before)

    @unittest.skipIf(os.name == "nt", "Windows symbolic-link permissions require a native acceptance run")
    def test_symlinked_user_file_cannot_escape_into_next_version(self):
        self.install(self.fixture_manifest())
        self.launch("record")
        config = self.runtime() / "config.ini"
        config.unlink()
        outside = Path(self.temporary.name) / "outside"
        outside.write_text("do not copy")
        config.symlink_to(outside)
        previous = (self.root / "runtime.json").read_bytes()
        self.install(self.fixture_manifest("v2"))
        self.cli("prepare", self.root, success=False)
        self.assertEqual((self.root / "runtime.json").read_bytes(), previous)
        self.assertEqual(outside.read_text(), "do not copy")

    @unittest.skipIf(os.name == "nt", "Orphan process lifecycle needs separate Windows acceptance")
    def test_killed_launcher_still_blocks_update_until_owned_child_exits(self):
        self.install(self.fixture_manifest())
        self.cli("prepare", self.root)
        runtime = self.runtime()
        process = subprocess.Popen(self.launch_command("hold"), env=self.launch_environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.wait_for(lambda: (runtime / "ready").exists())
            self.wait_for(lambda: (self.root / "session.json").exists()
                          and json.loads((self.root / "session.json").read_text())["child"] is not None)
            process.kill()
            # The owned child intentionally survives and still holds its inherited
            # stdout pipe. Reap only the launcher here, then test the orphan lease.
            process.wait(timeout=10)
            lease = json.loads((self.root / "session.json").read_text())
            diagnostic = subprocess.check_output([DOTNET, str(FIXTURE / "ClientLaunchFixture.dll"),
                                                  "inspect", str(lease["child"]["pid"])], text=True)
            print("Orphan identity observation:", json.dumps(lease), diagnostic.strip())
            before = self.state_bytes()
            self.install(self.fixture_manifest("v2"), success=False)
            self.assertEqual(self.state_bytes(), before)
            self.assertTrue((self.root / "session.json").exists())
        finally:
            (runtime / "stop").touch()
            process.communicate(timeout=10)
        # The session record must become a confirmed dead-child lease before the
        # next command can reclaim it. PID identity includes start time.
        def can_open():
            result = subprocess.run([*CLI, "status", str(self.root)], capture_output=True, timeout=10)
            return result.returncode == 0
        self.wait_for(can_open)
        self.assertFalse((self.root / "session.json").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
