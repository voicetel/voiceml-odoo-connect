from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import VoiceMLCase, sid


@tagged("post_install", "-at_install")
class TestCallAccess(VoiceMLCase):
    """Who sees which calls, and their recordings (security/ir.access.csv)."""

    def test_who_sees_a_call(self):
        far = self.env["res.company"].create({"name": "Far"})
        user, other, admin, plain = (
            new_test_user(
                self.env, f"vml_access_{name}", groups=f"base.group_user{more}"
            )
            for name, more in (
                ("user", ",voiceml_connector.group_voiceml_user"),
                ("other", ",voiceml_connector.group_voiceml_user"),
                ("admin", ",voiceml_connector.group_voiceml_admin"),
                ("plain", ""),
            )
        )
        links = {
            "own": {"user_id": user.id},
            "handoff": {"handoff_target_id": user.id},
            "colleague": {"peer_user_id": user.id},
            "group": {"ring_user_ids": [Command.set(user.ids)]},
            "other": {"user_id": other.id},
            "nobody": {},
            "far": {"user_id": user.id, "company_id": far.id},
        }
        calls = {
            name: self.env["voiceml.call"].create(
                {
                    "sid": sid("CA", 900 + index),
                    "direction": "inbound",
                    "company_id": self.company.id,
                    **values,
                }
            )
            for index, (name, values) in enumerate(links.items())
        }
        recordings = {
            name: self.env["voiceml.call.recording"].create(
                {"call_id": call.id, "sid": sid("RE", call.id), "leg_sid": call.sid}
            )
            for name, call in calls.items()
        }
        webhook = self.env.ref("voiceml_connector.user_voiceml_webhook")
        self.assertIn(far, webhook.company_ids, "it serves every company")
        theirs = {"own", "handoff", "colleague", "group"}
        here = set(links) - {"far"}
        for who, seen, operation in (
            (user, theirs, "read"),
            (user, set(), "write"),
            (other, {"other"}, "read"),
            (admin, here, "read"),
            (admin, here, "unlink"),
            (plain, set(), "read"),
            (webhook, here, "read"),
            (webhook, set(), "unlink"),
        ):
            for records in (calls, recordings):
                with self.subTest(user=who.login, operation=operation):
                    found = {
                        name
                        for name, record in records.items()
                        if record.with_user(who)
                        .with_context(allowed_company_ids=self.company.ids)
                        .has_access(operation)
                    }
                    self.assertEqual(found, seen)
