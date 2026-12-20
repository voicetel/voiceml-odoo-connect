from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import VoiceMLCase, sid

# the platform's dedicated test numbers
CUSTOMER = "+18029886911"
LINE = "+15005550006"
OTHER = "+12165280911"


@tagged("post_install", "-at_install")
class TestNumberCard(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = (
            "base.group_user,base.group_partner_manager,"
            "voiceml_connector.group_voiceml_user"
        )
        if "crm.lead" in cls.env:
            groups += ",sales_team.group_sale_salesman"
        cls.user = new_test_user(cls.env, "vml_card", groups=groups)
        cls.partner = cls.env["res.partner"].create(
            {"name": "Card Co", "phone": CUSTOMER, "email": "card@example.com"}
        )
        cls.Users = cls.env["res.users"].with_user(cls.user)

    def _call(self, n, **values):
        return self.env["voiceml.call"]._voiceml_log(
            self.company, sid("CA", n), "inbound", CUSTOMER, LINE, **values
        )

    def test_the_card_names_the_contact_and_its_history(self):
        self._call(1, user_id=self.user.id)
        self._call(2)  # another user's call: not theirs to read
        self.env["voiceml.call"]._voiceml_log(
            self.company, sid("CA", 3), "outbound", LINE, OTHER, user_id=self.user.id
        )
        card = self.Users.voiceml_phone_card("+1 802-988-6911")
        self.assertEqual(
            {k: card[k] for k in ("number", "partner_id", "name", "email", "shared")},
            {
                "number": CUSTOMER,
                "partner_id": self.partner.id,
                "name": "Card Co",
                "email": "card@example.com",
                "shared": False,
            },
        )
        self.assertEqual(
            [(line["kind"], line["direction"]) for line in card["history"]],
            [("call", "inbound")],
        )
        # records of the contact, for the apps installed, the user may read
        models = {line["model"] for line in card["related"]}
        if "crm.lead" in self.env:
            self.assertIn("crm.lead", models)
            # a salesman reads their own leads: the card counts what they read
            self.env["crm.lead"].create({"name": "Not theirs", "phone": CUSTOMER})
            lead = self.env["crm.lead"].create(
                {"name": "Lead by phone", "phone": CUSTOMER, "user_id": self.user.id}
            )
            card = self.Users.voiceml_phone_card(CUSTOMER)
            (leads,) = [line for line in card["related"] if line["model"] == "crm.lead"]
            self.assertEqual((leads["count"], leads["ids"]), (1, lead.ids))
        # a number two contacts share names nobody
        self.env["res.partner"].create({"name": "Twin", "phone": CUSTOMER})
        card = self.Users.voiceml_phone_card(CUSTOMER)
        self.assertEqual((card["partner_id"], card["shared"]), (False, True))
        outsider = new_test_user(self.env, "vml_card_out", groups="base.group_user")
        self.assertFalse(
            self.env["res.users"].with_user(outsider).voiceml_phone_card(CUSTOMER)
        )
        with self.assertRaisesRegex(UserError, "valid phone"):
            self.Users.voiceml_phone_card("abc")

    def test_a_call_logged_by_hand(self):
        partner_id = self.Users.voiceml_phone_log_call(
            CUSTOMER, "outbound", "answered", 5, "  Asked for a quote  "
        )
        self.assertEqual(partner_id, self.partner.id)
        note = self.partner.message_ids[0]
        self.assertIn("Outgoing call with", note.body)
        self.assertIn("answered, 5 min.", note.body)
        self.assertIn("Asked for a quote", note.body)
        # a number nobody has gets a contact named after it
        new_id = self.Users.voiceml_phone_log_call(OTHER, "inbound", "voicemail")
        self.assertEqual(self.env["res.partner"].browse(new_id).name, OTHER)
        twin = self.env["res.partner"].create({"name": "Twin", "phone": CUSTOMER})
        with self.assertRaisesRegex(UserError, "Several contacts"):
            self.Users.voiceml_phone_log_call(CUSTOMER, "inbound", "answered")
        twin.unlink()
        for args, error in (
            ((CUSTOMER, "sideways", "answered"), "direction"),
            ((CUSTOMER, "inbound", "great"), "direction"),
            ((CUSTOMER, "inbound", "answered", 601), "0 to 600"),
            ((CUSTOMER, "inbound", "answered", True), "0 to 600"),
        ):
            with self.assertRaisesRegex(UserError, error):
                self.Users.voiceml_phone_log_call(*args)

    def test_call_activities(self):
        call_type = self.env.ref("mail.mail_activity_data_call")
        today = fields.Date.context_today(self.partner)
        late = self.partner.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_call",
            date_deadline=today - timedelta(days=2),
            summary="Call back",
            user_id=self.user.id,
        )
        soon = self.partner.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_call",
            date_deadline=today + timedelta(days=3),
            user_id=self.user.id,
        )
        # neither someone else's nor a to-do
        self.partner.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_call", user_id=self.env.user.id
        )
        todo = self.partner.activity_schedule(
            act_type_xmlid="mail.mail_activity_data_todo", user_id=self.user.id
        )
        lines = self.Users.voiceml_phone_activities()
        self.assertEqual(
            [(line["id"], line["state"], line["number"]) for line in lines],
            [(late.id, "overdue", CUSTOMER), (soon.id, "planned", CUSTOMER)],
        )
        self.assertEqual(lines[0]["summary"], "Call back")
        self.assertEqual(lines[1]["summary"], call_type.name)
        self.assertEqual(lines[0]["res_name"], "Card Co")
        # rescheduled, then done with the call's summary and a follow-up
        self.Users.voiceml_phone_activity_reschedule(
            soon.id, fields.Date.to_string(today)
        )
        self.assertEqual(soon.date_deadline, today)
        with self.assertRaisesRegex(UserError, "new date"):
            self.Users.voiceml_phone_activity_reschedule(soon.id, "soon")
        call = self._call(4, user_id=self.user.id)
        call.summary = "Wants two units."
        self.Users.voiceml_phone_activity_done(late.id, "Reached them", True, True)
        self.assertFalse(late.active, "done: kept archived, as Odoo keeps it")
        done = self.partner.message_ids.filtered(
            lambda message: "Reached them" in (message.body or "")
        )
        self.assertIn("Wants two units.", done.body)
        follow = self.partner.activity_ids.filtered(
            lambda activity: activity.summary == "Follow up on the call"
        )
        self.assertEqual(
            (follow.user_id, follow.date_deadline),
            (self.user, today + timedelta(days=1)),
        )
        for wrong in (todo.id, "x", 0):
            with self.assertRaises(AccessError):
                self.Users.voiceml_phone_activity_done(wrong)
        # a user who lost the browser phone has no call activities to act on
        self.user.group_ids -= self.env.ref("voiceml_connector.group_voiceml_user")
        with self.assertRaisesRegex(AccessError, "Only VoiceML users"):
            self.Users.voiceml_phone_activity_done(soon.id)
