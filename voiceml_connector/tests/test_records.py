import importlib.util

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tools import SQL, file_path, mute_logger

from ..tools import client
from .common import FakeApi, VoiceMLCase, sid


@tagged("post_install", "-at_install")
class TestRecords(VoiceMLCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.number = cls.env["voiceml.number"].create(
            {"phone": "+15005550006", "sid": sid("PN", 1)}
        )
        cls.user = new_test_user(
            cls.env,
            "vml_user",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        cls.partner_model = cls.env.ref("base.model_res_partner")

    def test_number_constraints(self):
        for vals in (
            {"phone": "5550006", "sid": sid("PN", 2)},
            {"phone": "+15005550007", "sid": "XX1"},
        ):
            with self.assertRaises(ValidationError):
                self.env["voiceml.number"].create(vals)
        far = self.env["res.company"].create({"name": "Far"})
        stranger = new_test_user(
            self.env,
            "vml_stranger",
            groups="base.group_user",
            company_id=far.id,
            company_ids=far.ids,
        )
        with self.assertRaisesRegex(ValidationError, "number's company"):
            self.number.with_context(voiceml_sync=True).user_id = stranger
        app = self.env["voiceml.app"].create({"name": "Menu"})
        with self.assertRaises(ValidationError):
            self.number.with_context(voiceml_sync=True).write(
                {"user_id": self.user.id, "app_id": app.id}
            )
        self.number.with_context(voiceml_sync=True).user_id = self.user
        with self.assertRaisesRegex(ValidationError, "one destination"):
            self.number.with_context(voiceml_sync=True).ring_user_ids = [
                Command.set([self.user.id])
            ]

    def test_business_hours(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        number = self.number.with_context(voiceml_sync=True)
        self.assertTrue(number._voiceml_open(), "no schedule means always open")
        number.write({"business_hours": True, "business_hours_tz": "UTC"})
        # 2026-12-11 is a Friday, 2026-12-13 a Sunday
        self.assertTrue(
            number._voiceml_open(datetime(2026, 12, 11, 10, tzinfo=ZoneInfo("UTC")))
        )
        self.assertFalse(
            number._voiceml_open(datetime(2026, 12, 11, 20, tzinfo=ZoneInfo("UTC")))
        )
        self.assertFalse(
            number._voiceml_open(datetime(2026, 12, 13, 10, tzinfo=ZoneInfo("UTC")))
        )
        number.write({"open_fri": 22.0, "close_fri": 6.0})  # wraps past midnight
        self.assertTrue(
            number._voiceml_open(datetime(2026, 12, 11, 23, tzinfo=ZoneInfo("UTC")))
        )
        self.assertFalse(
            number._voiceml_open(datetime(2026, 12, 11, 10, tzinfo=ZoneInfo("UTC")))
        )
        with self.assertRaisesRegex(ValidationError, "0 to 24"):
            number.open_fri = 25.0

    def test_call_record_link(self):
        self.number.with_context(voiceml_sync=True).target_model_id = self.partner_model
        call = self.env["voiceml.call"].create(
            {
                "sid": sid("CA", 90),
                "company_id": self.company.id,
                "direction": "inbound",
                "to_number": self.number.phone,
                "from_number": "+15005550100",
                "user_id": self.user.id,
            }
        )
        with self.assertRaisesRegex(UserError, "record target"):
            self.env["voiceml.call"].create(
                {
                    "sid": sid("CA", 91),
                    "company_id": self.company.id,
                    "direction": "inbound",
                    "from_number": "+15005550100",
                }
            ).action_create_record()
        action = call.action_create_record()
        self.assertEqual(
            (action["res_model"], action["view_mode"]), ("res.partner", "form")
        )
        self.assertEqual(call.record_model_id.model, "res.partner")
        record = self.env["res.partner"].browse(call.record_res_id)
        self.assertEqual(
            (record.name, record.parent_id, record.company_id),
            ("Call from +15005550100", call.partner_id, self.company),
        )
        self.assertEqual(call.partner_id.phone, "+15005550100")
        self.assertEqual(call.action_open_record()["res_id"], record.id)

    def test_target_defaults(self):
        number = self.number.with_context(voiceml_sync=True)
        number.write(
            {
                "target_model_id": self.partner_model.id,
                "target_defaults": "{'comment': 'sms', 'color': 3}",
            }
        )
        self.assertEqual(
            number._voiceml_target_defaults(), {"comment": "sms", "color": 3}
        )
        # computed but editable fields can be set; computed read-only ones cannot
        number.write({"target_defaults": "{'lang': 'en_US'}"})
        with self.assertRaises(ValidationError):
            number.write({"target_defaults": "{'commercial_partner_id': 1}"})
        self.assertEqual(number._fields["target_model_id"].ondelete, "set null")
        for defaults in (
            "{'comment': __import__('os')}",
            "[1, 2]",
            "{'nope': 1}",
            "{'id': 5}",
            "{'display_name': 'x'}",
            "{'category_id': [(6, 0, [1])]}",
            "{'comment': ['x']}",
            "{",
        ):
            with self.subTest(defaults=defaults), self.assertRaises(ValidationError):
                number.write({"target_defaults": defaults})
        with self.assertRaises(ValidationError):
            number.write(
                {
                    "target_model_id": self.env.ref("base.model_res_country").id,
                    "target_defaults": False,
                }
            )
        with self.assertRaises(ValidationError):
            number.write({"target_model_id": False, "target_defaults": "{}"})

    def test_push_on_save(self):
        api = FakeApi()
        with self.mock_api(api):
            self.number.user_id = self.user
        ((path, form),) = api.updates
        self.assertEqual(path, f"IncomingPhoneNumbers/{sid('PN', 1)}.json")
        self.assertEqual(
            form["VoiceUrl"], "https://odoo.example.com/voiceml/webhook/number"
        )
        self.assertEqual(
            form["StatusCallback"],
            "https://odoo.example.com/voiceml/webhook/call-status",
        )
        self.assertEqual(form["SmsUrl"], "https://odoo.example.com/voiceml/webhook/sms")
        self.assertEqual(
            {form["VoiceMethod"], form["SmsMethod"], form["StatusCallbackMethod"]},
            {"POST"},
        )
        with self.mock_api(api):
            self.number.write({"ignored": True})
            self.number.user_id = False
            self.number.with_context(voiceml_sync=True).write({"ignored": False})
        self.assertEqual(len(api.updates), 1, "ignored and sync writes are not pushed")

    def test_push_needs_https(self):
        self.env["ir.config_parameter"].sudo().set_str(
            "web.base.url", "http://odoo.example.com"
        )
        with self.assertRaisesRegex(UserError, "https"):
            self.number.user_id = self.user

    def test_app_method_constraint(self):
        App = self.env["voiceml.app"]
        partner = self.partner_model.id
        for name in ("message_post", "voiceml_route_missing", "voiceml_route_X"):
            with self.subTest(name=name), self.assertRaises(ValidationError):
                App.create(
                    {
                        "name": "M",
                        "app_type": "method",
                        "method_model_id": partner,
                        "method_name": name,
                    }
                )
        with self.assertRaises(ValidationError):
            App.create({"name": "M", "app_type": "method"})

    def test_app_mirror(self):
        api = FakeApi()
        app = self.env["voiceml.app"].create({"name": "Menu"})
        with self.mock_api(api), client.client(self.company) as sdk:
            app._voiceml_mirror(sdk)
            first = app.sid
            app._voiceml_mirror(sdk)
            self.assertEqual(app.sid, first)
            api.apps.clear()
            app._voiceml_mirror(sdk)
        self.assertNotEqual(app.sid, first, "a vanished remote app is recreated")
        self.assertEqual(
            api.apps[app.sid]["VoiceUrl"],
            f"https://odoo.example.com/voiceml/webhook/app/{app.id}",
        )

    def test_caller_ids(self):
        CallerId = self.env["voiceml.caller.id"]
        external = CallerId.create({"phone": "+1 802 988 6911", "name": "Desk"})
        self.assertEqual(external.phone, "+18029886911")
        with self.assertRaisesRegex(ValidationError, "This caller ID already exists"):
            CallerId.create({"phone": external.phone})
        with self.assertRaises(ValidationError):
            CallerId.create({"phone": "nope"})
        with self.assertRaises(ValidationError):
            external.is_default = True
        api = FakeApi()
        with self.mock_api(api):
            external.action_verify()
        self.assertEqual(
            (external.state, external.validation_code), ("pending", "123456")
        )
        (form,) = api.validations
        self.assertEqual(form["PhoneNumber"], "+18029886911")
        self.assertEqual(
            form["StatusCallback"],
            f"https://odoo.example.com/voiceml/webhook/caller-id?caller_id={external.id}",
        )
        external.sudo().state = "validated"
        with self.assertRaises(UserError):
            external.action_verify()
        with self.assertRaisesRegex(UserError, "new caller ID"):
            external.phone = "+18029885911"
        reader = new_test_user(
            self.env,
            "vml_reader",
            groups="base.group_user,voiceml_connector.group_voiceml_user",
        )
        fresh = CallerId.create({"phone": "+12084081911"})
        with self.mock_api(api), self.assertRaises(AccessError):
            fresh.with_user(reader).action_verify()
        self.assertEqual(len(api.validations), 1, "no call for a read-only user")
        other = CallerId.create({"phone": "+12165285911", "kind": "did"})
        other.sudo().state = "validated"
        external.action_set_default()
        other.action_set_default()
        self.assertEqual((external.is_default, other.is_default), (False, True))
        with self.assertRaises(ValidationError):
            external.is_default = True

    def test_caller_default_unique_index_and_migration(self):
        CallerId = self.env["voiceml.caller.id"]
        legacy = CallerId.create(
            {"phone": "+15005551000", "company_id": self.company.id}
        )
        first = CallerId.create(
            {"phone": "+15005551001", "company_id": self.company.id}
        )
        second = CallerId.create(
            {"phone": "+15005551002", "company_id": self.company.id}
        )
        other_company = self.env["res.company"].create({"name": "Other Caller"})
        other = CallerId.create(
            {"phone": "+15005551003", "company_id": other_company.id}
        )
        (first | second | other).sudo().write({"state": "validated"})
        self.env.cr.execute(
            "SELECT indexdef FROM pg_indexes"
            " WHERE tablename = 'voiceml_caller_id' AND indexdef LIKE '%is_default%'"
        )
        indexdefs = [row[0] for row in self.env.cr.fetchall()]
        self.assertEqual(len(indexdefs), 1)
        self.assertIn("UNIQUE INDEX", indexdefs[0])
        self.assertIn("WHERE is_default", indexdefs[0])

        first.action_set_default()
        second.action_set_default()
        other.action_set_default()
        self.assertEqual(
            (first.is_default, second.is_default, other.is_default),
            (False, True, True),
        )

        self.env.cr.execute(
            "SELECT indexname FROM pg_indexes"
            " WHERE tablename = 'voiceml_caller_id' AND indexdef LIKE '%is_default%'"
        )
        for (name,) in self.env.cr.fetchall():
            self.env.cr.execute(SQL("DROP INDEX %s", SQL.identifier(name)))
        self.env.cr.execute(
            "UPDATE voiceml_caller_id SET is_default = TRUE WHERE id IN %s",
            [tuple((legacy | first | second).ids)],
        )
        (legacy | first | second).invalidate_recordset(["is_default"])

        path = file_path("voiceml_connector/migrations/20.0.2.37.0/pre-caller-ids.py")
        spec = importlib.util.spec_from_file_location("voiceml_pre_2_34", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.migrate(self.env.cr, "19.0.2.33.0")
        (legacy | first | second).invalidate_recordset(["is_default"])
        self.assertEqual(
            (legacy.is_default, first.is_default, second.is_default, other.is_default),
            (False, True, False, True),
        )
        module.migrate(self.env.cr, "19.0.2.33.0")
        (legacy | first | second).invalidate_recordset(["is_default"])
        self.assertEqual(
            (legacy.is_default, first.is_default, second.is_default, other.is_default),
            (False, True, False, True),
        )

    def test_user_fields(self):
        own = self.user.with_user(self.user)
        own.write(
            {
                "voiceml_phone": "+15005550011",
                "voiceml_screen": False,
                "voiceml_ring_timeout": 30,
            }
        )
        self.assertEqual(self.user.voiceml_phone, "+15005550011")
        for vals in ({"voiceml_phone": "0123"}, {"voiceml_ring_timeout": 2}):
            with self.assertRaises(ValidationError):
                own.write(vals)
        other = new_test_user(self.env, "vml_other", groups="base.group_user")
        with self.assertRaises(AccessError):
            other.with_user(self.user).write({"voiceml_phone": "+15005550012"})
        self.assertTrue(other.voiceml_screen, "screening is on by default")

    def test_user_cannot_configure(self):
        with self.assertRaises(AccessError):
            self.number.with_user(self.user).write({"ignored": True})
        with self.assertRaises(AccessError):
            self.env["voiceml.app"].with_user(self.user).search([])

    def test_business_hours_past_midnight(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        number = self.number.with_context(voiceml_sync=True)
        # Thursday keeps 9 to 17; Friday opens at 22 and closes Saturday at 6
        number.write(
            {
                "business_hours": True,
                "business_hours_tz": "UTC",
                "open_fri": 22.0,
                "close_fri": 6.0,
            }
        )
        # 2026-12-11 is a Friday
        for day, hour, expected in (
            (11, 1, False),  # Friday morning belongs to Thursday, which closed at 17
            (11, 23, True),
            (12, 1, True),  # Saturday morning is still Friday night
            (12, 7, False),
        ):
            with self.subTest(day=day, hour=hour):
                self.assertEqual(
                    number._voiceml_open(
                        datetime(2026, 12, day, hour, tzinfo=ZoneInfo("UTC"))
                    ),
                    expected,
                )
        # equal hours mean closed all day, also at that very hour
        number.write({"open_fri": 9.0, "close_fri": 9.0})
        self.assertFalse(
            number._voiceml_open(datetime(2026, 12, 11, 9, tzinfo=ZoneInfo("UTC")))
        )

    def test_holidays(self):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        number = self.number.with_context(voiceml_sync=True)
        number.write({"business_hours": True, "business_hours_tz": "UTC"})
        holidays = self.env["voiceml.holiday"]
        utc = ZoneInfo("UTC")

        def add(day, name="", **hours):
            return holidays.create(
                {
                    "number_id": number.id,
                    "name": name,
                    "date": date(2026, 12, day),
                    **hours,
                }
            )

        def open_on(day, hour, tz="UTC"):
            return number._voiceml_open(
                datetime(2026, 12, day, hour, tzinfo=ZoneInfo(tz))
            )

        # 2026-12-18 is a Friday (open 9 to 17) and the 19th a Saturday (closed)
        party = add(18, "Christmas party")
        self.assertFalse(open_on(18, 10), "a holiday closes a working day")
        self.assertTrue(open_on(11, 10), "the other Fridays are unchanged")
        party.write({"open": 10.0, "close": 13.0})
        self.assertFalse(open_on(18, 9))
        self.assertTrue(open_on(18, 12), "the holiday's own hours replace the day's")
        self.assertFalse(open_on(18, 14))
        add(19, "Inventory", open=8.0, close=11.0)
        self.assertTrue(open_on(19, 9), "a holiday opens a closed day for its hours")
        self.assertFalse(open_on(19, 12))

        # a holiday night owns the next morning, as a weekday's does
        add(31, "New Year's Eve", open=20.0, close=2.0)  # a Thursday
        self.assertTrue(open_on(31, 23))
        self.assertTrue(number._voiceml_open(datetime(2027, 1, 1, 1, tzinfo=utc)))
        self.assertFalse(number._voiceml_open(datetime(2027, 1, 1, 3, tzinfo=utc)))

        # a holiday without hours has no night, so it cancels the weekday's
        number.write({"open_fri": 22.0, "close_fri": 6.0})
        self.assertTrue(open_on(11, 23))
        self.assertTrue(open_on(12, 1), "Saturday morning is Friday night")
        add(11, "Closed Friday")
        self.assertFalse(open_on(11, 23))
        self.assertFalse(open_on(12, 1))

        # a holiday is a date in the number's timezone: Friday 25 December at
        # 00:30 in UTC is still Thursday 24 December at 16:30 in Los Angeles
        number.write(
            {
                "open_fri": 9.0,
                "close_fri": 17.0,
                "business_hours_tz": "America/Los_Angeles",
            }
        )
        christmas = add(24, "Christmas Day")
        thursday_noon = datetime(2026, 12, 24, 20, 30, tzinfo=utc)
        thursday_evening = datetime(2026, 12, 25, 0, 30, tzinfo=utc)
        friday_morning = datetime(2026, 12, 25, 18, 30, tzinfo=utc)
        self.assertFalse(number._voiceml_open(thursday_noon))
        self.assertFalse(
            number._voiceml_open(thursday_evening),
            "the date is taken in the number's timezone, not in UTC",
        )
        self.assertTrue(number._voiceml_open(friday_morning))
        christmas.unlink()
        self.assertTrue(number._voiceml_open(thursday_evening))

        # without a schedule there is nothing for a holiday to override
        number.business_hours = False
        self.assertTrue(open_on(18, 23) and open_on(19, 12))
        number.business_hours = True

        with self.assertRaisesRegex(ValidationError, "0 to 24"):
            party.close = 25.0
        # VoiceML users read the holidays and cannot change them
        holidays = self.env["voiceml.holiday"].search([])
        self.assertTrue(holidays)
        self.assertEqual(
            self.env["voiceml.holiday"].with_user(self.user).search_count([]),
            len(holidays),
        )
        with self.assertRaises(AccessError):
            holidays[:1].with_user(self.user).write({"name": "Mine"})

    @mute_logger("odoo.sql_db")
    def test_a_number_sid_is_unique_per_company(self):
        """A number moved to another account keeps its SID at the provider."""
        Number = self.env["voiceml.number"].with_context(voiceml_sync=True)
        far = self.env["res.company"].create({"name": "Far"})
        moved = Number.create(
            {"phone": "+15005550991", "sid": self.number.sid, "company_id": far.id}
        )
        self.assertEqual(moved.sid, self.number.sid)
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            Number.create(
                {"phone": "+15005550992", "sid": self.number.sid, "company_id": far.id}
            )

    @mute_logger("odoo.sql_db")
    def test_holiday_date_unique(self):
        from datetime import date

        holiday = self.env["voiceml.holiday"].create(
            {"number_id": self.number.id, "date": date(2026, 12, 25)}
        )
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env["voiceml.holiday"].create(
                {"number_id": self.number.id, "date": date(2026, 12, 25)}
            )
        self.assertEqual(self.env["voiceml.holiday"].search_count([]), 1)
        self.assertIn("2026", holiday.display_name)
        holiday.name = "Christmas Day"
        self.assertTrue(holiday.display_name.startswith("Christmas Day"))

    def test_ring_group_size(self):
        members = self.env["res.users"].create(
            [{"name": f"Member {n}", "login": f"vml_ring_{n}"} for n in range(11)]
        )
        number = self.number.with_context(voiceml_sync=True)
        number.ring_user_ids = [Command.set(members[:10].ids)]
        with self.assertRaisesRegex(ValidationError, "at most 10 members"):
            number.ring_user_ids = [Command.set(members.ids)]

    def test_own_caller_id_is_checked(self):
        CallerId = self.env["voiceml.caller.id"]
        valid = CallerId.create({"phone": "+18029886911"})
        valid.sudo().state = "validated"
        unverified = CallerId.create({"phone": "+12084081911"})
        far = self.env["res.company"].create({"name": "Far"})
        foreign = CallerId.create({"phone": "+12165285911", "company_id": far.id})
        foreign.sudo().state = "validated"
        own = self.user.with_user(self.user)
        own.write({"voiceml_caller_id_id": valid.id})
        self.assertEqual(self.user.voiceml_caller_id_id, valid)
        for caller_id in (unverified, foreign):
            with self.assertRaisesRegex(ValidationError, "validated caller ID"):
                own.write({"voiceml_caller_id_id": caller_id.id})

    def test_dial_number(self):
        self.company.country_id = self.env.ref("base.us")
        Users = self.env["res.users"].with_user(self.user)
        self.assertEqual(Users.voiceml_dial_number("(802) 988-6911"), "+18029886911")
        self.assertEqual(Users.voiceml_dial_number("+18029886911"), "+18029886911")
        # the browser phone has no extensions: a short number is not dialed
        for garbage in ("", "call me", "1234567", "12ab", None, 101, " 101 "):
            self.assertIs(Users.voiceml_dial_number(garbage), False)
        outsider = new_test_user(self.env, "vml_outsider", groups="base.group_user")
        self.assertIs(
            self.env["res.users"]
            .with_user(outsider)
            .voiceml_dial_number("+18029886911"),
            False,
        )
