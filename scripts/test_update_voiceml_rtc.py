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
FAKE_NPM = """#!/usr/bin/env bash
set -eu
registry='--registry https://registry.npmjs.org/'
package=$TEST_PACKAGE
pack="pack $registry --pack-destination ${5-} --ignore-scripts --silent"
case "$*" in
    "view --prefer-online $registry $package@latest version")
        printf '%s\\n' "$TEST_LATEST" ;;
    "view $registry $package@9.8.7 dist.integrity")
        printf '%s\\n' "$TEST_INTEGRITY" ;;
    "$pack $package@9.8.7")
        cp "$TEST_ARCHIVE" "$5/"
        basename "$TEST_ARCHIVE" ;;
    *)
        printf 'Unexpected npm invocation: %s\\n' "$*" >&2
        exit 1 ;;
esac
"""
LOADER = """import {{loadJS}} from "@web/core/assets";

export const SDK_VERSION = "{version}";
export const SDK_URL = `/static/lib/sdk.min.js?v=${{SDK_VERSION}}`;
"""


class TestUpdateVoiceMLRTC(unittest.TestCase):
    provider = "voiceml"
    package = "@voicetel.com/voiceml-rtc"
    bundle_dir = "voiceml_connector/static/lib/voiceml-rtc"
    bundle_member = "dist/browser/voiceml-rtc.min.js"
    license = "LICENSE"
    loader_path = "voiceml_connector/static/src/webphone/sdk.esm.js"

    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        workspace = Path(temporary.name)
        self.bundle = workspace / self.bundle_dir
        self.bundle.mkdir(parents=True)
        self.loader = workspace / self.loader_path
        self.loader.parent.mkdir(parents=True)
        self.pin_loader("1.2.3")
        scripts = workspace / "scripts"
        scripts.mkdir()
        self.script = shutil.copyfile(UPDATE_SCRIPT, scripts / UPDATE_SCRIPT.name)
        npm = workspace / "npm"
        npm.write_text(FAKE_NPM)
        npm.chmod(0o755)
        archive = workspace / f"{self.package[1:].replace('/', '-')}-9.8.7.tgz"
        self.files = {
            Path(self.bundle_member).name: b"published bundle\n",
            self.license: b"published license\n",
            "VERSION": b"9.8.7\n",
        }
        with tarfile.open(archive, "w:gz") as package:
            for member in (self.bundle_member, self.license):
                content = self.files[Path(member).name]
                info = tarfile.TarInfo(f"package/{member}")
                info.size = len(content)
                package.addfile(info, io.BytesIO(content))
        digest = hashlib.sha512(archive.read_bytes()).digest()
        self.env = {
            **os.environ,
            "PATH": f"{workspace}{os.pathsep}{os.environ['PATH']}",
            "TEST_PACKAGE": self.package,
            "TEST_LATEST": "9.8.7",
            "TEST_INTEGRITY": "sha512-" + base64.b64encode(digest).decode("ascii"),
            "TEST_ARCHIVE": str(archive),
        }

    def pin_loader(self, version):
        self.loader.write_text(LOADER.format(version=version))

    def assertLoaderPinned(self, version):
        self.assertEqual(self.loader.read_text(), LOADER.format(version=version))

    def run_updater(self, mode, error=None):
        result = subprocess.run(
            ["bash", self.script, mode, self.provider],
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
        for filename, content in self.files.items():
            self.assertEqual((self.bundle / filename).read_bytes(), content)
        self.assertLoaderPinned("9.8.7")
        self.run_updater("--check")
        self.run_updater("--verify")

    def test_check_and_verify_reject_a_loader_pinned_to_another_version(self):
        self.run_updater("--update")
        self.pin_loader("9.8.6")
        for mode in ("--check", "--verify"):
            with self.subTest(mode=mode):
                self.run_updater(
                    mode, error=f"SDK_VERSION in {self.loader_path} is 9.8.6"
                )
                self.assertLoaderPinned("9.8.6")

    def test_update_needs_a_version_to_pin_before_writing(self):
        self.loader.write_text("export const SDK_URL = '/static/lib/sdk.min.js';\n")
        self.run_updater(
            "--update", error=f"No SDK_VERSION to pin in {self.loader_path}"
        )
        self.assertEqual(list(self.bundle.iterdir()), [])

    def test_verify_rejects_each_mismatched_file_without_changing_it(self):
        self.pin_loader("9.8.7")
        for filename, content in self.files.items():
            (self.bundle / filename).write_bytes(content)
        for filename, content in self.files.items():
            with self.subTest(filename=filename):
                path = self.bundle / filename
                changed = content + b"\n"
                path.write_bytes(changed)
                self.run_updater("--verify", error=f"{filename} does not match")
                self.assertEqual(path.read_bytes(), changed)
                path.write_bytes(content)

    def test_latest_check_leaves_pin_unchanged(self):
        self.run_updater("--update")
        self.env["TEST_LATEST"] = "9.8.8"
        self.run_updater("--verify")
        self.run_updater("--check", error=f"{self.package}@9.8.8")
        for filename, content in self.files.items():
            self.assertEqual((self.bundle / filename).read_bytes(), content)
        self.assertLoaderPinned("9.8.7")

    def test_update_rejects_bad_integrity_before_writing(self):
        self.env["TEST_INTEGRITY"] = "sha512-invalid"
        self.run_updater("--update", error="tarball integrity check failed")
        self.assertEqual(list(self.bundle.iterdir()), [])
        self.assertLoaderPinned("1.2.3")

    def test_update_rejects_prerelease_latest(self):
        self.env["TEST_LATEST"] = "9.8.7-rc.1"
        self.run_updater("--update", error="Expected a stable RTC SDK version")
        self.assertEqual(list(self.bundle.iterdir()), [])


class TestUpdateTwilioVoice(TestUpdateVoiceMLRTC):
    provider = "twilio"
    package = "@twilio/voice-sdk"
    bundle_dir = "voiceml_twilio_phone/static/lib/twilio-voice"
    bundle_member = "dist/twilio.min.js"
    license = "LICENSE.md"
    loader_path = "voiceml_twilio_phone/static/src/sdk.esm.js"


if __name__ == "__main__":
    unittest.main()
