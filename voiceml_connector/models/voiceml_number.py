import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import plaintext2html

from odoo.addons.base.models.res_partner import _tzs

from ..tools import client
from ..tools import media as media_tools


# spoken defaults, in the language of ``env`` (see tools.spoken.spoken_text)
def default_closed_message(env):
    return env._("We are closed right now. Please call back during business hours.")


def default_ring_greeting(env):
    return env._(
        "No one is available right now. Please leave a message after the tone."
    )


E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")
PHONE_SID = re.compile(r"^PN[0-9A-Za-z]{32}$")
MESSAGE_SID = re.compile(r"^(SM|MM)[0-9A-Za-z]{32}$")
NUM_MEDIA = re.compile(r"[0-9]{1,2}")  # ASCII only: str.isdigit() accepts "²"
MAX_MEDIA = 10
# the provider documents at most ten simultaneous <Number> nouns in one <Dial>
MAX_RING_GROUP = 10
DESTINATIONS = ("user_id", "app_id", "agent_id", "menu_id", "queue_id")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
HOUR_FIELDS = tuple(f"{end}_{day}" for day in WEEKDAYS for end in ("open", "close"))


class VoiceMLNumber(models.Model):
    _name = "voiceml.number"
    _description = "VoiceML Phone Number"
    _inherit = ["voiceml.target.mixin"]
    _order = "phone"
    _rec_name = "phone"

    phone = fields.Char("Number", required=True, readonly=True)
    sid = fields.Char("SID", required=True, readonly=True, index=True)
    friendly_name = fields.Char(readonly=True)
    voiceml_sms_capable = fields.Boolean("Can Send SMS", readonly=True)
    voiceml_mms_capable = fields.Boolean("Can Send Picture Messages", readonly=True)
    voiceml_capabilities_synced = fields.Boolean(readonly=True, copy=False)
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda s: s.env.company
    )
    ignored = fields.Boolean(help="Leave this number's configuration alone.")
    user_id = fields.Many2one("res.users", "Ring User", domain=[("share", "=", False)])
    app_id = fields.Many2one("voiceml.app", check_company=True)
    agent_id = fields.Many2one("voiceml.agent", check_company=True)
    menu_id = fields.Many2one("voiceml.menu", check_company=True)
    queue_id = fields.Many2one("voiceml.queue", check_company=True)
    record_calls = fields.Boolean(
        "Record User Calls",
        help="Record calls routed to a user, from when the user answers.",
    )
    business_hours = fields.Boolean(
        "Answer Within Hours",
        help="Answer calls to a user only inside the weekly schedule.",
    )
    business_hours_tz = fields.Selection(
        _tzs,
        "Timezone",
        default=lambda self: self._default_business_hours_tz(),
        required=True,
    )
    open_mon = fields.Float("Monday Opens", default=9.0)
    close_mon = fields.Float("Monday Closes", default=17.0)
    open_tue = fields.Float("Tuesday Opens", default=9.0)
    close_tue = fields.Float("Tuesday Closes", default=17.0)
    open_wed = fields.Float("Wednesday Opens", default=9.0)
    close_wed = fields.Float("Wednesday Closes", default=17.0)
    open_thu = fields.Float("Thursday Opens", default=9.0)
    close_thu = fields.Float("Thursday Closes", default=17.0)
    open_fri = fields.Float("Friday Opens", default=9.0)
    close_fri = fields.Float("Friday Closes", default=17.0)
    open_sat = fields.Float("Saturday Opens", default=0.0)
    close_sat = fields.Float("Saturday Closes", default=0.0)
    open_sun = fields.Float("Sunday Opens", default=0.0)
    close_sun = fields.Float("Sunday Closes", default=0.0)
    closed_action = fields.Selection(
        [("message", "Play a message"), ("voicemail", "Go to voicemail")],
        "When Closed",
        default="message",
        required=True,
    )
    holiday_ids = fields.One2many("voiceml.holiday", "number_id", "Holidays", copy=True)
    closed_message = fields.Text(
        "Message When Closed",
        default=lambda self: default_closed_message(self.env.company._voiceml_spoken()),
    )
    call_record = fields.Boolean(
        "Create a Record From Calls",
        help="Create a record of the target model for each call to this number.",
    )
    ring_user_ids = fields.Many2many(
        "res.users",
        "voiceml_number_ring_user_rel",
        "number_id",
        "user_id",
        "Ring Group",
        domain=[("share", "=", False)],
        help="Ring all these users at once; the first to answer takes the call.",
    )
    ring_timeout = fields.Integer("Rings For", default=20)
    ring_greeting = fields.Text(
        "Voicemail Greeting",
        default=lambda self: default_ring_greeting(self.env.company._voiceml_spoken()),
    )

    # per company, as for the SIP resources: a provider keeps a number's SID when
    # it moves between accounts, and each company's sync only sees its own
    _sid_uniq = models.Constraint(
        "UNIQUE (company_id, sid)", "This number is already synced."
    )

    @api.constrains("call_record", "target_model_id")
    def _check_call_target(self):
        for number in self:
            if number.call_record and not number.target_model_id:
                raise ValidationError(
                    self.env._("Choose a target model to create records from calls.")
                )

    @api.constrains("queue_id", "menu_id", "app_id", "company_id")
    def _check_queue_company(self):
        # check_company on a field supplies a form domain; the number model
        # doesn't opt into automatic company checks on every write.
        self._check_destination_company()

    def _check_destination_company(self):
        # another company's menu or app could not be read by the webhook, which
        # answers in the number's company
        self._check_company(["queue_id", "menu_id", "app_id"])

    @api.constrains("phone", "sid")
    def _check_identity(self):
        for number in self:
            if not E164.fullmatch(number.phone) or not PHONE_SID.fullmatch(number.sid):
                raise ValidationError(self.env._("Invalid phone number or SID."))

    @api.constrains(*DESTINATIONS, "ring_user_ids", "ring_timeout")
    def _check_destination(self):
        for number in self:
            destinations = sum(bool(number[name]) for name in DESTINATIONS)
            if destinations + bool(number.ring_user_ids) > 1:
                raise ValidationError(
                    self.env._("Route a number to one destination only.")
                )
            if number.agent_id and number.agent_id.company_id != number.company_id:
                raise ValidationError(
                    self.env._("The agent must belong to the number's company.")
                )
            if number.user_id and number.company_id not in number.user_id.company_ids:
                raise ValidationError(
                    self.env._("The user must belong to the number's company.")
                )
            if len(number.ring_user_ids) > MAX_RING_GROUP:
                raise ValidationError(
                    self.env._("A ring group has at most %s members.", MAX_RING_GROUP)
                )
            for member in number.ring_user_ids:
                if number.company_id not in member.company_ids:
                    raise ValidationError(
                        self.env._(
                            "Ring group members must belong to the number's company."
                        )
                    )
            if not 5 <= number.ring_timeout <= 600:
                raise ValidationError(
                    self.env._("The ring timeout is 5 to 600 seconds.")
                )

    @api.model
    def _default_business_hours_tz(self):
        """The company's own time zone (its contact's), else UTC."""
        tz = self.env.company.partner_id.tz
        return tz if tz in dict(_tzs) else "UTC"

    @api.constrains(*HOUR_FIELDS, "business_hours_tz")
    def _check_hours(self):
        for number in self:
            if number.business_hours_tz not in dict(_tzs):
                raise ValidationError(self.env._("Choose a timezone."))
            for name in HOUR_FIELDS:
                if not 0 <= number[name] <= 24:
                    raise ValidationError(
                        self.env._("Open and close hours are 0 to 24.")
                    )

    def _voiceml_hours(self, day):
        """The hours that apply to ``day``: a holiday's, else the weekday's."""
        self.ensure_one()
        for holiday in self.holiday_ids:
            if holiday.date == day:
                return holiday.open, holiday.close
        weekday = WEEKDAYS[day.weekday()]
        return self[f"open_{weekday}"], self[f"close_{weekday}"]

    def _voiceml_open(self, now=None):
        """True when the schedule allows a call now, in the number's timezone.

        A holiday replaces the weekday's hours for its date. A day that closes
        after midnight (opening later than it closes) owns the next morning.
        """
        self.ensure_one()
        if not self.business_hours:
            return True
        now = now or datetime.now(ZoneInfo("UTC"))
        try:
            local = now.astimezone(ZoneInfo(self.business_hours_tz))
        except ZoneInfoNotFoundError:
            return False
        today = local.date()
        hour = local.hour + local.minute / 60
        # a day that closes after midnight (open > close) owns the next morning
        open_, close = self._voiceml_hours(today - timedelta(days=1))
        if open_ > close and hour < close:
            return True
        open_, close = self._voiceml_hours(today)
        if open_ == close:
            return False
        if open_ < close:
            return open_ <= hour < close
        return hour >= open_

    def write(self, vals):
        result = super().write(vals)
        watched = {*DESTINATIONS, "ring_user_ids", "ignored"}
        if not self.env.context.get("voiceml_sync") and watched & set(vals):
            self.filtered(lambda n: not n.ignored)._voiceml_push()
        return result

    def _voiceml_push(self):
        for company, numbers in self.grouped("company_id").items():
            urls = {
                key: company._voiceml_signed_url(f"/voiceml/webhook/{path}")
                for key, path in (
                    ("voice_url", "number"),
                    ("status_callback", "call-status"),
                    ("sms_url", "sms"),
                )
            }
            if not all(urls.values()):
                raise UserError(
                    self.env._("Odoo's base URL must use https for the voice provider.")
                )
            with client.client(company) as sdk:
                for number in numbers:
                    sdk.incoming_phone_numbers.update(
                        number.sid,
                        voice_method="POST",
                        status_callback_method="POST",
                        sms_method="POST",
                        **urls,
                    )

    def _voiceml_can_mms(self, sdk):
        """Whether this sender can carry picture messages, cached when synced."""
        self.ensure_one()
        if not self.voiceml_capabilities_synced and self.sid:
            remote = sdk.incoming_phone_numbers.get(self.sid)
            caps = remote.capabilities
            if caps is not None:
                self.sudo().write(
                    {
                        "voiceml_sms_capable": bool(caps.sms),
                        "voiceml_mms_capable": bool(caps.mms),
                        "voiceml_capabilities_synced": True,
                    }
                )
                return bool(caps.mms)
            return False
        return bool(self.voiceml_mms_capable)

    def _voiceml_media(self, company, message_sid, params):
        """Return validated media items and links for items not stored."""
        count = params.get("NumMedia", "0")
        media_count = min(int(count), MAX_MEDIA) if NUM_MEDIA.fullmatch(count) else 0
        items = []
        links = []
        seen = set()
        total = 0
        for index in range(media_count):
            url = params.get(f"MediaUrl{index}", "")
            remaining = media_tools.MAX_MEDIA_BYTES - total
            if remaining <= 0:
                links.append(url)
                continue
            item = media_tools.fetch(
                company,
                url,
                message_sid,
                params.get(f"MediaContentType{index}", ""),
                remaining=remaining,
            )
            if not item:
                links.append(url)
                continue
            if item.sid in seen:
                continue
            if total + len(item.content) > media_tools.MAX_MEDIA_BYTES:
                links.append(url)
                continue
            seen.add(item.sid)
            total += len(item.content)
            items.append(item)
        return items, links

    @api.model
    def _voiceml_receive_sms(self, company, params):
        sid, sender = params.get("MessageSid", ""), params.get("From", "")
        if not MESSAGE_SID.fullmatch(sid) or not E164.fullmatch(sender):
            return
        # the webhook user may not read or post on the target records; the
        # target is chosen below from data this method validates itself
        env = self.sudo().with_company(company).env
        message_id = f"<voiceml-{sid}@{company.id}>"
        if self._voiceml_sms_seen(message_id):
            return
        # Download before any partner/target creation: a retry response must
        # not commit an orphan contact or route a later retry elsewhere.
        items, links = self._voiceml_media(company, sid, params)
        partner = env["voiceml.call"]._voiceml_partner(sender)
        target = self._voiceml_sms_target(
            env, company, sender, params.get("To", ""), partner
        )
        if not target:
            target = partner or env["res.partner"].create(
                {"name": sender, "phone": sender, "company_id": company.id}
            )
            partner = target
        body = plaintext2html(params.get("Body", ""))
        for link in links:
            if link.startswith("https://") and " " not in link:
                body += Markup('<p><a href="%s" target="_blank">%s</a></p>') % (
                    link,
                    link,
                )
        message = target.message_post(
            body=body,
            message_type="sms",
            subtype_xmlid="mail.mt_comment",
            author_id=partner.id or False,
            message_id=message_id,
            attachments=[(item.name, item.content) for item in items],
        )
        mimetypes = {item.name: item.mimetype for item in items}
        for attachment in message.attachment_ids:
            if attachment.name in mimetypes:
                attachment.mimetype = mimetypes[attachment.name]
        message.sudo().write(
            {"voiceml_sms_number": sender, "voiceml_sms_inbound": True}
        )
        # the panels ask what they may read: the number is not told to all
        env["res.users"]._voiceml_phone_tell(company, "voiceml_phone/sms", {})

    @api.model
    def _voiceml_sms_seen(self, message_id):
        """True when this inbound message was already posted; race-safe.

        The provider may deliver one message twice at the same moment. The
        advisory lock makes the second request wait until the first one has
        committed; it is taken with raw SQL because the ORM has no advisory
        locks, and the only value is passed as a parameter. This transaction's
        snapshot may predate that commit, so the check itself reads through a
        fresh cursor.
        """
        self.env.cr.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [message_id])
        with self.env.registry.cursor() as cr:
            Message = api.Environment(cr, SUPERUSER_ID, {})["mail.message"]
            return bool(
                Message.search_count([("message_id", "=", message_id)], limit=1)
            )

    @api.model
    def _voiceml_sms_target(self, env, company, sender, line, partner):
        # Thread on protected conversation metadata of real SMS messages,
        # never on mutable mail.notification rows.
        message = env["mail.message"].search(
            [
                ("message_type", "=", "sms"),
                ("voiceml_sms_number", "=", sender),
                ("voiceml_sms_inbound", "=", False),
                ("record_company_id", "=", company.id),
            ],
            order="id desc",
            limit=1,
        )
        if message and message.model and message.res_id and message.model in env:
            record = env[message.model].browse(message.res_id).exists()
            if record and "message_post" in dir(record):
                # The message's company describes the original send. A
                # shared target is valid, but one since moved elsewhere isn't.
                record_company = (
                    record.company_id if "company_id" in record._fields else False
                )
                if not record_company or record_company == company:
                    return record
        number = env["voiceml.number"].search_fetch(
            [("phone", "=", line), ("company_id", "=", company.id)],
            ["target_model_id", "target_defaults"],
            limit=1,
        )
        if number.target_model_id:
            return number._voiceml_make_record(
                company, partner, env._("SMS from %s", sender)
            )
        return None
