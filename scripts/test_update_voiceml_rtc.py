"""Offline tests for the RTC SDK updater's npm and filesystem boundary."""

import base64
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

UPDATE_SCRIPT = Path(__file__).with_name("update-voiceml-rtc.sh")
ARCHIVE_NAME = "voicetel.com-voiceml-rtc-9.8.7.tgz"
FILES = {
    "voiceml-rtc.min.js": b"published bundle\n",
    "LICENSE": b"published license\n",
    "VERSION": b"9.8.7\n",
}

FAKE_NPM = """#!/usr/bin/env bash
set -eu
registry='--registry https://registry.npmjs.org/'
package=@voicetel.com/voiceml-rtc
pack="pack $registry --pack-destination ${5-} --ignore-scripts --silent"
case "$*" in
    "view --prefer-online $registry $package@latest version")
        printf '%s\\n' "$TEST_LATEST" ;;
    "view $registry $package@9.8.7 dist.integrity")
        printf '%s\\n' "$TEST_INTEGRITY" ;;
    "$pack $package@9.8.7")
        cp "$TEST_ARCHIVE" "$5/" ;;
    *)
        printf 'Unexpected npm invocation: %s\\n' "$*" >&2
        exit 1 ;;
esac
"""


class TestUpdateVoiceMLRTC(unittest.TestCase):
    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        workspace = Path(temporary.name)
        self.bundle = workspace / "voiceml_connector/static/lib/voiceml-rtc"
        self.bundle.mkdir(parents=True)
        scripts = workspace / "scripts"
        scripts.mkdir()
        self.script = shutil.copyfile(UPDATE_SCRIPT, scripts / UPDATE_SCRIPT.name)
        npm = workspace / "npm"
        npm.write_text(FAKE_NPM)
        npm.chmod(0o755)
        archive = workspace / ARCHIVE_NAME
        with tarfile.open(archive, "w:gz") as package:
            for member, filename in (
                ("package/dist/browser/voiceml-rtc.min.js", "voiceml-rtc.min.js"),
                ("package/LICENSE", "LICENSE"),
            ):
                content = FILES[filename]
                info = tarfile.TarInfo(member)
                info.size = len(content)
                package.addfile(info, io.BytesIO(content))
        digest = hashlib.sha512(archive.read_bytes()).digest()
        self.env = {
            **os.environ,
            "PATH": f"{workspace}{os.pathsep}{os.environ['PATH']}",
            "TEST_LATEST": "9.8.7",
            "TEST_INTEGRITY": "sha512-" + base64.b64encode(digest).decode("ascii"),
            "TEST_ARCHIVE": str(archive),
        }

    def run_updater(self, *args, error=None):
        result = subprocess.run(
            ["bash", self.script, *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)

    def test_update_pins_latest_and_writes_published_files(self):
        self.run_updater("--update")
        for filename, content in FILES.items():
            self.assertEqual((self.bundle / filename).read_bytes(), content)
        self.run_updater()

    def test_check_rejects_each_mismatched_file_without_changing_it(self):
        for filename, content in FILES.items():
            (self.bundle / filename).write_bytes(content)
        for filename, content in FILES.items():
            with self.subTest(filename=filename):
                path = self.bundle / filename
                path.write_bytes(b"stale\n")
                self.run_updater("--check", error=f"{filename} does not match")
                self.assertEqual(path.read_bytes(), b"stale\n")
                path.write_bytes(content)

    def test_update_rejects_bad_integrity_before_writing(self):
        self.env["TEST_INTEGRITY"] = "sha512-invalid"
        self.run_updater("--update", error="tarball integrity check failed")
        self.assertEqual(list(self.bundle.iterdir()), [])

    def test_update_rejects_prerelease_latest(self):
        self.env["TEST_LATEST"] = "9.8.7-rc.1"
        self.run_updater("--update", error="Expected a stable RTC SDK version")
        self.assertEqual(list(self.bundle.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
