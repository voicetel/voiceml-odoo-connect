import json
import tempfile
from pathlib import Path

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from ..tools import profile


@tagged("post_install", "-at_install")
class TestProfile(TransactionCase):
    def test_shipped_file_is_valid(self):
        self.assertIsNone(profile.ERROR)
        self.assertEqual(
            profile.get(self.env, "voiceml")["api_host"], "voiceml.voicetel.com"
        )
        self.assertEqual(profile.get(self.env, "twilio")["relay_attributes"], "*")
        voiceml = profile.get(self.env, "voiceml")
        # the platform takes sendDigits, language and the session's
        # interruptible and speechTimeout (callBroadcast #443, #446)
        self.assertTrue(voiceml["send_digits"])
        self.assertTrue(voiceml["language_switch"])
        self.assertTrue(
            {"interruptible", "speechTimeout", "applicationReconnect"}.issubset(
                voiceml["relay_attributes"]
            )
        )
        self.assertEqual(
            profile.get(self.env, "twilio")["provider_attributes"], "per_call"
        )
        # per-call speech providers on the platform (callBroadcast #448), checked
        # live with every provider pair in #358 and Google speech in #219
        self.assertEqual(voiceml["provider_attributes"], "per_call")
        self.assertTrue(
            {"ttsProvider", "transcriptionProvider"}.issubset(
                voiceml["relay_attributes"]
            )
        )

    def _load(self, data, tmp_name="bad.json"):
        path = self.tmp_dir / tmp_name
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return profile.load(path)

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp_dir = Path(tmp.name)

    def test_invalid_files(self):
        good = dict(profile.PROFILES)
        cases = [
            "{not json",
            {"voiceml": good["voiceml"]},
            {**good, "other": good["voiceml"]},
            {**good, "twilio": {**good["twilio"], "send_digits": "yes"}},
            {**good, "twilio": {**good["twilio"], "api_host": "https://x.com"}},
            {**good, "twilio": {**good["twilio"], "relay_attributes": "url"}},
            {**good, "voiceml": {**good["voiceml"], "provider_attributes": "x"}},
            {**good, "voiceml": {**good["voiceml"], "extra": 1}},
        ]
        for case in cases:
            profiles, error = self._load(case)
            self.assertIsNone(profiles, case)
            self.assertIn("bad.json", error)
        self.assertIsNone(profile.load(self.tmp_dir / "missing.json")[0])

    def test_invalid_file_blocks_calls(self):
        self.patch(profile, "ERROR", "bad.json: broken")
        with self.assertRaisesRegex(UserError, "calls are blocked"):
            profile.get(self.env, "voiceml")

    def test_unknown_provider(self):
        with self.assertRaises(UserError):
            profile.get(self.env, "other")
