from unittest.mock import patch

import httpx

from odoo.exceptions import AccessError
from odoo.service.model import call_kw
from odoo.tests import Command, new_test_user, tagged

from .common import ACCOUNT_SID, VoiceMLCase, json_response, sid

VICTIM_NUMBER = "+15005559444"
ATTACKER_NUMBER = "+15005559555"


def message_response(form, number=1):
    return json_response(
        {
            "sid": sid("SM", 92000 + number),
            "account_sid": ACCOUNT_SID,
            "api_version": "2010-04-01",
            "to": form["To"],
            "from": form["From"],
            "body": form.get("Body") or "",
            "status": "queued",
            "num_segments": "1",
            "num_media": "0",
            "direction": "outbound-api",
            "date_created": "Fri, 11 Dec 2026 11:00:00 +0000",
            "date_updated": "Fri, 11 Dec 2026 11:00:00 +0000",
            "uri": f"/Messages/{sid('SM', 92000 + number)}.json",
        },
        201,
    )


@tagged("post_install", "-at_install")
class TestSmsForgery(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Number = cls.env["voiceml.number"].with_context(voiceml_sync=True)
        cls.line = Number.create(
            {
                "phone": "+15005559301",
                "sid": sid("PN", 9201),
                "company_id": cls.company.id,
            }
        )
        cls.line.write(
            {
                "voiceml_sms_capable": True,
                "voiceml_mms_capable": True,
                "voiceml_capabilities_synced": True,
            }
        )
        cls.company.write({"voiceml_sms": True, "voiceml_sms_number_id": cls.line.id})
        cls.attacker_target = cls.env["res.partner"].create(
            {
                "name": "Attacker Owned Contact",
                "phone": ATTACKER_NUMBER,
                "company_id": cls.company.id,
            }
        )
        cls.user = new_test_user(
            cls.env,
            "vml_forgery_user",
            groups="base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user",
            company_id=cls.company.id,
            company_ids=[Command.set([cls.company.id])],
        )

    def deliver_inbound(self, sms_sid, sender=VICTIM_NUMBER):
        params = {
            "MessageSid": sms_sid,
            "From": sender,
            "To": self.line.phone,
            "Body": "Inbound from victim",
        }
        with patch.object(type(self.env["bus.bus"]), "_sendone"):
            self.env["voiceml.number"]._voiceml_receive_sms(self.company, params)
        return (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    (
                        "message_id",
                        "=",
                        f"<voiceml-{sms_sid}@{self.company.id}>",
                    )
                ],
                limit=1,
            )
        )

    def test_direct_message_create_and_write_metadata_refused(self):
        Message = self.env["mail.message"].with_user(self.user)
        # Sanity: the user may create ordinary messages on this contact.
        normal = Message.create(
            {
                "model": "res.partner",
                "res_id": self.attacker_target.id,
                "body": "ordinary message",
                "message_type": "comment",
            }
        )
        self.assertFalse(normal.voiceml_sms_number)

        forged_vals = {
            "model": "res.partner",
            "res_id": self.attacker_target.id,
            "body": "forged sms row",
            "message_type": "sms",
            "record_company_id": self.company.id,
            "voiceml_sms_number": VICTIM_NUMBER,
            "voiceml_sms_inbound": True,
        }
        with self.assertRaises(AccessError), self.cr.savepoint():
            Message.create(forged_vals)
        with self.assertRaises(AccessError), self.cr.savepoint():
            call_kw(
                Message,
                "create",
                [
                    {
                        "model": "res.partner",
                        "res_id": self.attacker_target.id,
                        "body": "forged via rpc",
                        "message_type": "sms",
                        "record_company_id": self.company.id,
                        "voiceml_sms_number": VICTIM_NUMBER,
                    }
                ],
                {},
            )

        # Forged default_* context keys are ignored on non-sudo create.
        clean_default = (
            Message.with_context(
                default_voiceml_sms_number=VICTIM_NUMBER,
                default_voiceml_sms_inbound=True,
            )
            .create(
                {
                    "model": "res.partner",
                    "res_id": self.attacker_target.id,
                    "body": "defaults ignored",
                    "message_type": "sms",
                }
            )
            .sudo()
        )
        self.assertFalse(clean_default.voiceml_sms_number)
        self.assertFalse(clean_default.voiceml_sms_inbound)

        # A user allowed to write the message still may not touch metadata.
        writable = Message.create(
            {
                "model": "res.partner",
                "res_id": self.attacker_target.id,
                "body": "writable body",
                "message_type": "comment",
            }
        )
        for vals in (
            {"voiceml_sms_number": VICTIM_NUMBER},
            {"voiceml_sms_inbound": True},
            {"voiceml_sms_number": False, "voiceml_sms_inbound": False},
        ):
            with self.assertRaises(AccessError), self.cr.savepoint():
                writable.write(vals)
        writable.invalidate_recordset()
        self.assertFalse(writable.voiceml_sms_number)
        self.assertFalse(writable.voiceml_sms_inbound)

        self.assertFalse(
            self.env["mail.message"]
            .sudo()
            .search_count([("body", "=", "forged sms row")])
        )

    def test_notification_create_and_write_refused_for_sms_fields(self):
        Notif = self.env["mail.notification"].with_user(self.user)
        readable_message = self.attacker_target.message_post(
            body="readable message",
            subtype_xmlid="mail.mt_comment",
        )
        # Sanity check base access: user can read message and notification create
        # only fails because of the SMS fields we protect.
        base_notif = Notif.create(
            {
                "mail_message_id": readable_message.id,
                "notification_type": "inbox",
                "res_partner_id": self.user.partner_id.id,
            }
        )
        self.assertTrue(base_notif.id)

        with self.assertRaises(AccessError), self.cr.savepoint():
            Notif.create(
                {
                    "mail_message_id": readable_message.id,
                    "notification_type": "sms",
                    "res_partner_id": self.user.partner_id.id,
                    "sms_number": VICTIM_NUMBER,
                }
            )
        with self.assertRaises(AccessError), self.cr.savepoint():
            call_kw(
                Notif,
                "create",
                [
                    {
                        "mail_message_id": readable_message.id,
                        "notification_type": "sms",
                        "res_partner_id": self.user.partner_id.id,
                        "sms_number": VICTIM_NUMBER,
                    }
                ],
                {},
            )
        with self.assertRaises(AccessError), self.cr.savepoint():
            Notif.create(
                {
                    "mail_message_id": readable_message.id,
                    "notification_type": "inbox",
                    "res_partner_id": self.user.partner_id.id,
                    "sms_number": VICTIM_NUMBER,
                }
            )

        # Framework SMS notifications are created via sudo() and keep working.
        items = []

        def handler(request):
            form = httpx.QueryParams(request.content.decode())
            items.append(form)
            return message_response(form, len(items))

        with self.mock_api(handler):
            self.attacker_target._message_sms(
                "Real sms",
                partner_ids=[],
                sms_numbers=[ATTACKER_NUMBER],
            )
        framework_notif = (
            self.env["mail.notification"]
            .sudo()
            .search(
                [
                    ("notification_type", "=", "sms"),
                    ("sms_number", "=", ATTACKER_NUMBER),
                    ("mail_message_id.model", "=", "res.partner"),
                    ("mail_message_id.res_id", "=", self.attacker_target.id),
                ],
                order="id desc",
                limit=1,
            )
        )
        self.assertTrue(framework_notif, "framework sudo notification created")
        self.assertTrue(framework_notif.sms_id_int, "linked to a real sms.sms row")

        # Give the user their own SMS notification row to attempt to tamper with.
        second_message = self.attacker_target.message_post(
            body="second message",
            subtype_xmlid="mail.mt_comment",
        )
        own_notif = (
            self.env["mail.notification"]
            .sudo()
            .create(
                {
                    "mail_message_id": second_message.id,
                    "notification_type": "sms",
                    "res_partner_id": self.user.partner_id.id,
                    "sms_number": ATTACKER_NUMBER,
                }
            )
        )
        for vals in (
            {"sms_number": VICTIM_NUMBER},
            {"sms_id_int": framework_notif.sms_id_int},
            {"notification_type": "sms"},
        ):
            with self.assertRaises(AccessError), self.cr.savepoint():
                own_notif.with_user(self.user).write(vals)
        # Ordinary read-state updates on own notifications are unaffected.
        own_notif.with_user(self.user).write({"is_read": True})
        self.assertTrue(own_notif.is_read)
        own_notif.invalidate_recordset()
        self.assertEqual(own_notif.sms_number, ATTACKER_NUMBER)

    def test_forged_panel_entries_absent_and_inbound_routing_safe(self):
        Users = self.env["res.users"].with_user(self.user)
        Message = self.env["mail.message"].with_user(self.user)
        Notif = self.env["mail.notification"].with_user(self.user)

        with self.assertRaises(AccessError), self.cr.savepoint():
            Message.create(
                {
                    "model": "res.partner",
                    "res_id": self.attacker_target.id,
                    "body": "forged panel entry",
                    "message_type": "sms",
                    "record_company_id": self.company.id,
                    "voiceml_sms_number": VICTIM_NUMBER,
                    "voiceml_sms_inbound": True,
                }
            )
        msg = Message.create(
            {
                "model": "res.partner",
                "res_id": self.attacker_target.id,
                "body": "decoy message",
                "message_type": "comment",
            }
        )
        with self.assertRaises(AccessError), self.cr.savepoint():
            Notif.create(
                {
                    "mail_message_id": msg.id,
                    "notification_type": "sms",
                    "res_partner_id": self.user.partner_id.id,
                    "sms_number": VICTIM_NUMBER,
                }
            )

        # Even a rogue notification row that already exists (e.g. old data or
        # another module) cannot steer inbound routing: target selection reads
        # protected message metadata instead of notifications.
        rogue_msg = (
            self.env["mail.message"]
            .sudo()
            .create(
                {
                    "model": "res.partner",
                    "res_id": self.attacker_target.id,
                    "body": "rogue message on attacker target",
                    "message_type": "sms",
                    "record_company_id": self.company.id,
                }
            )
        )
        self.assertFalse(rogue_msg.voiceml_sms_number)
        self.env["mail.notification"].sudo().create(
            {
                "mail_message_id": rogue_msg.id,
                "notification_type": "sms",
                "res_partner_id": self.user.partner_id.id,
                "sms_number": VICTIM_NUMBER,
                "sms_id_int": 0,
            }
        )

        numbers_in_threads = [t["number"] for t in Users.voiceml_phone_threads()]
        self.assertNotIn(VICTIM_NUMBER, numbers_in_threads)
        self.assertEqual(Users.voiceml_phone_thread(VICTIM_NUMBER)["messages"], [])

        inbound = self.deliver_inbound(sid("SM", 92101))
        self.assertTrue(inbound, "inbound SMS message posted")
        self.assertEqual(inbound.message_type, "sms")
        self.assertTrue(inbound.voiceml_sms_inbound)
        self.assertEqual(inbound.voiceml_sms_number, VICTIM_NUMBER)
        self.assertNotEqual(inbound.res_id, self.attacker_target.id)
        self.assertEqual(inbound.model, "res.partner")

        # Positive control: a real outbound SMS row to VICTIM_NUMBER on a real
        # target sets protected metadata and future replies thread there.
        legit_target = self.env["res.partner"].create(
            {
                "name": "Legit Victim Contact",
                "phone": VICTIM_NUMBER,
                "company_id": self.company.id,
            }
        )
        items = []

        def handler(request):
            form = httpx.QueryParams(request.content.decode())
            items.append(form)
            return message_response(form, len(items))

        with self.mock_api(handler):
            legit_target._message_sms(
                "Legitimate outbound to victim",
                partner_ids=[],
                sms_numbers=[VICTIM_NUMBER],
            )
        outbound = (
            self.env["mail.message"]
            .sudo()
            .search(
                [
                    ("model", "=", "res.partner"),
                    ("res_id", "=", legit_target.id),
                    ("message_type", "=", "sms"),
                ],
                order="id desc",
                limit=1,
            )
        )
        self.assertEqual(outbound.voiceml_sms_number, VICTIM_NUMBER)

        second = self.deliver_inbound(sid("SM", 92102))
        self.assertEqual(
            (second.model, second.res_id), ("res.partner", legit_target.id)
        )
